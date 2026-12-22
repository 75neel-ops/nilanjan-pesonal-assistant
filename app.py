import os
import json
import re
from urllib.parse import quote_plus
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from typing import Any

import requests
import streamlit as st
from google import genai
from google.genai import types
from openai import OpenAI

APP_NAME = "Traditional Kitchen Intelligence"
APP_SUBTITLE = "Ancient Food Wisdom Meets Modern Nutrition"
TIMEOUT = 10
HEADERS = {"User-Agent": "TraditionalKitchenIntelligence/0.1 (educational research app)"}

st.set_page_config(page_title=APP_NAME, page_icon="🌿", layout="wide")

st.markdown("""
<style>
:root { color-scheme: light; }
.block-container { max-width: 1180px; padding-top: 2rem; padding-bottom: 4rem; }
.hero { padding: 2rem 2.2rem; border-radius: 22px; background: linear-gradient(125deg,#183f35,#376b50); color: white; margin-bottom: 1.2rem; }
.hero h1 { color: white; font-size: clamp(2rem,4vw,3rem); margin: 0; }
.hero p { color: #e2f0e6; font-size: 1.05rem; margin-bottom: 0; }
.kicker { letter-spacing: .13em; font-size: .72rem; font-weight: 700; color: #d4e9d8; }
.section-note { color: #64756a; font-size: .92rem; }
div[data-testid="stMetric"] { background: #f2f7f2; padding: 12px; border-radius: 12px; }
</style>
""", unsafe_allow_html=True)

SYSTEMS = [
    "Ayurveda",
    "Unani",
    "Siddha",
    "Traditional Chinese dietary therapy",
    "Tibetan traditional dietary knowledge",
    "Historical Greek / Hippocratic dietary ideas",
    "Persian traditional food and dietary knowledge",
    "Traditional Mediterranean food pattern",
]
DEPTHS = ["Quick practical review", "Detailed research report", "Deep historical and comparative research"]

def secret(name: str) -> str:
    try:
        return str(st.secrets.get(name, "")).strip()
    except Exception:
        return os.getenv(name, "").strip()

def safe_get(url: str, params: dict | None = None) -> Any:
    try:
        response = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
        return response.json()
    except Exception:
        return {}

def search_openalex(query: str, limit: int = 6) -> list[dict]:
    data = safe_get("https://api.openalex.org/works", {
        "search": query, "per-page": limit,
        "select": "id,display_name,publication_year,doi,authorships,primary_location,type"
    })
    results = []
    for item in data.get("results", []):
        authors = [a.get("author", {}).get("display_name", "") for a in item.get("authorships", [])[:4]]
        loc = item.get("primary_location") or {}
        source = loc.get("source") or {}
        results.append({
            "title": item.get("display_name") or "Untitled work",
            "year": item.get("publication_year"),
            "authors": ", ".join(x for x in authors if x),
            "journal": source.get("display_name", ""),
            "url": item.get("doi") or item.get("id", ""),
            "kind": "Scholarly work",
        })
    return results

def search_crossref(query: str, limit: int = 5) -> list[dict]:
    data = safe_get("https://api.crossref.org/works", {"query": query, "rows": limit})
    results = []
    for item in data.get("message", {}).get("items", []):
        title = (item.get("title") or [""])[0]
        if not title:
            continue
        authors = []
        for a in item.get("author", [])[:4]:
            authors.append(" ".join(x for x in [a.get("given", ""), a.get("family", "")] if x))
        doi = item.get("DOI", "")
        results.append({
            "title": title,
            "year": (item.get("published-print") or item.get("published-online") or {}).get("date-parts", [[None]])[0][0],
            "authors": ", ".join(authors),
            "journal": (item.get("container-title") or [""])[0],
            "url": f"https://doi.org/{doi}" if doi else item.get("URL", ""),
            "kind": "Publication metadata",
        })
    return results

def search_books(query: str, limit: int = 5) -> list[dict]:
    data = safe_get("https://www.googleapis.com/books/v1/volumes", {"q": query, "maxResults": limit})
    results = []
    for item in data.get("items", []):
        info = item.get("volumeInfo", {})
        results.append({
            "title": info.get("title", "Untitled book"),
            "year": (info.get("publishedDate") or "")[:4],
            "authors": ", ".join(info.get("authors", [])),
            "journal": info.get("publisher", ""),
            "url": info.get("infoLink", ""),
            "kind": "Book catalogue record",
        })
    return results

def search_archive(query: str, limit: int = 5) -> list[dict]:
    data = safe_get("https://archive.org/advancedsearch.php", {
        "q": f'({query}) AND mediatype:(texts)',
        "fl[]": ["identifier", "title", "creator", "year"],
        "rows": limit, "page": 1, "output": "json",
    })
    results = []
    for item in data.get("response", {}).get("docs", []):
        ident = item.get("identifier", "")
        results.append({
            "title": item.get("title", "Untitled digitised item"),
            "year": item.get("year", ""),
            "authors": item.get("creator", ""),
            "journal": "Internet Archive catalogue",
            "url": f"https://archive.org/details/{ident}" if ident else "",
            "kind": "Digitised archive catalogue record",
        })
    return results

def discover_sources(query: str) -> list[dict]:
    # Run independent catalogue searches concurrently to avoid four serial network waits.
    gathered = []
    searchers = (search_openalex, search_crossref, search_books, search_archive)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(fn, query) for fn in searchers]
        for future in as_completed(futures, timeout=12):
            try:
                gathered.extend(future.result())
            except Exception:
                continue
    unique = {}
    for item in gathered:
        key = re.sub(r"\W+", "", item.get("title", "").lower())
        if key and key not in unique:
            unique[key] = item
    return list(unique.values())[:16]

def generate_meal_ideas(ingredients: str, meal_type: str, extra_preferences: str, language: str, provider: str, api_key: str, model: str) -> str:
    if "বাংলা" in language or "Bengali" in language:
        language_instruction = "Write the entire answer in clear, natural Bengali using Bengali script. Keep recipe names in common English only when useful."
    else:
        language_instruction = "Write the entire answer in English."
    prompt = f"""
You are a practical everyday cooking assistant. Suggest exactly 4 realistic dishes the user can make mainly with the ingredients they already have.
Meal occasion: {meal_type}
Ingredients available: {ingredients}
Extra preferences: {extra_preferences or "None"}
{language_instruction}

Keep this SIMPLE. Do not include history, Ayurveda, medicinal claims, long explanations, nutrition essays or background.
For each of the 4 ideas provide:
- Dish name
- Which available ingredients it uses
- Only the additional ingredients needed, clearly marked OPTIONAL or REQUIRED
- 3 to 5 short cooking steps
- Approximate preparation/cooking time
Prioritise recipes that use the available ingredients. Do not assume the user has ingredients they did not list. Offer sensible optional additions only, and clearly separate them from essentials. Avoid recommending an ingredient that conflicts with the user's stated restrictions.
End with one short note asking them to tell you which dish they want to cook if they want a full recipe.
"""
    if provider == "OpenAI":
        client = OpenAI(api_key=api_key)
        response = client.responses.create(model=model, input=prompt)
        return response.output_text or "No suggestions were returned. Please try again."
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model, contents=prompt,
        config=types.GenerateContentConfig(temperature=0.45),
    )
    return response.text or "No suggestions were returned. Please try again."


def search_youtube_videos(query: str, api_key: str = "") -> list[dict]:
    if api_key:
        data = safe_get("https://www.googleapis.com/youtube/v3/search", {
            "part": "snippet", "q": query, "type": "video",
            "maxResults": 3, "key": api_key,
        })
        videos = []
        for item in data.get("items", []):
            video_id = item.get("id", {}).get("videoId")
            snippet = item.get("snippet", {})
            if video_id:
                videos.append({
                    "title": snippet.get("title", "YouTube recipe"),
                    "url": f"https://www.youtube.com/watch?v={video_id}",
                    "channel": snippet.get("channelTitle", ""),
                })
        if videos:
            return videos
    return [{
        "title": f"Search YouTube for {query}",
        "url": f"https://www.youtube.com/results?search_query={quote_plus(query)}",
        "channel": "YouTube search",
    }]


def make_prompt(data: dict, sources: list[dict]) -> str:
    selected_language = data.get("language", "English")
    if "বাংলা" in selected_language or "Bengali" in selected_language:
        language_rule = "MANDATORY LANGUAGE RULE: Write the entire response in natural, fluent Bengali (বাংলা), using Bengali script. All headings, explanations, tables, recipe steps, nutrition notes, cautions and follow-up outputs must be in Bengali. Keep only proper names, scientific names, standard abbreviations and source titles in their original language where appropriate. Do not switch to English merely because the follow-up task instruction is written in English."
    else:
        language_rule = "MANDATORY LANGUAGE RULE: Write the entire response in English."
    return f"""
You are the research and culinary reasoning assistant for {APP_NAME}.
Prepare a substantial, carefully structured report from the user's recipe details and the discovery records below.
Do not invent historical facts, citations, manuscript quotations, dates, origins, medical effects, or source contents.
Search records are discovery metadata, not proof that you have read the full publication. Explicitly say when a historical claim needs verification from the original text.
Separate:
A. documented culinary history and cautious historical interpretation;
B. traditional concepts and claims attributed to the named systems;
C. modern nutrition evidence and its limitations;
D. practical cooking advice;
E. modern, evidence-informed dietitian-style guidance.
Never diagnose, prescribe treatment, promise disease prevention/cure, or tell users to stop medical care.
The dietitian-style section is general educational nutrition guidance, not a personalised clinical diet prescription. Do not claim to be a registered dietitian. Do not infer the user's health conditions, body weight, calorie needs or nutrient deficiencies.
Do not assume one tradition agrees with another. Do not label a food simply healthy/unhealthy.
For each suggested alteration, state the ingredient/method change, approximate quantity or method where possible, culinary impact, traditional rationale, and what modern evidence can or cannot say.
For modern dietitian-style guidance, assess portion balance, protein, fibre, vegetables, whole grains or legumes where relevant, cooking fats, sodium, added sugars if relevant, and cooking method. Offer realistic ingredient swaps that preserve the dish's identity. Give portion guidance only as a cautious general range and explain that needs vary by person. If exact ingredient quantities are missing, do not invent calories or macros; identify what information would be needed for a reliable estimate. Include a brief "when to seek individual dietitian advice" note for diabetes, kidney disease, cardiovascular disease, pregnancy, food allergies, eating disorders, or other clinical dietary needs. Avoid restrictive or moralising language.
Mention uncertainty and safety issues, including allergies, foodborne safety, and possible herb/medicine interactions where relevant.
If ingredients are missing, begin with the dish name and cuisine, explain that ingredient-level analysis is provisional, and list typical ingredients only as possibilities that vary by region and household. Do not present assumed ingredients as the user's actual recipe. Invite the user to add ingredients for a more precise second analysis. If quantities are missing, state that nutritional calculations are not reliable and ask for weights in a later refinement.
Avoid repetitive filler. Use detailed connected prose, useful tables, and clear headings. Respond in the user's selected report language.

USER RECIPE AND PREFERENCES:
{json.dumps(data, ensure_ascii=False, indent=2)}

DISCOVERY RECORDS (metadata only; not full-text evidence):
{json.dumps(sources, ensure_ascii=False, indent=2)}

REPORT STRUCTURE:
1. Executive overview and what can realistically be transformed
2. Original recipe: ingredient and method assessment
3. Historical background of the dish (documented vs uncertain)
4. Ingredient histories and traditional uses across selected systems
5. Comparable traditional foods from other regions, with similarities and differences
6. Transformation options: conservative, balanced, and tradition-led
7. Detailed adapted recipe with quantities and method
8. Traditional wellness interpretation (clearly labelled as traditional belief)
9. Modern nutrition perspective (no unsupported health promises)
10. Modern dietitian-style suggestions: portion balance, protein and fibre, vegetables, cooking fats, sodium, practical swaps, and realistic serving guidance
11. Safety, suitability and when individual registered-dietitian advice is important
12. Source guide: what each discovery record may help investigate; do not claim to have read it
13. Further research questions and evidence gaps

{language_rule}
The user's selected report language is: {selected_language}
"""

def generate_report(data: dict, sources: list[dict], provider: str, api_key: str, model: str) -> str:
    prompt = make_prompt(data, sources)
    if provider == "OpenAI":
        client = OpenAI(api_key=api_key)
        response = client.responses.create(model=model, input=prompt)
        return response.output_text or "The model returned an empty report. Please try again."
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.35),
    )
    return response.text or "The model returned an empty report. Please try again."

with st.sidebar:
    st.markdown("## 🌿 Kitchen Intelligence")
    st.caption("A research-led companion for everyday cooking.")
    page = st.radio("Workspace", [
        "Recipe Transformation",
        "What Can I Cook? (Ingredients to Meals)",
        "Food & Ingredient Research",
        "About this project",
    ])
    st.divider()
    st.markdown("**Research principles**")
    st.caption("Traditional knowledge is presented as traditional knowledge. Modern evidence and general dietitian-style guidance are assessed separately. No cure claims.")

st.markdown(f"""
<div class="hero">
  <div class="kicker">TRADITIONAL FOOD • HISTORY • WELLNESS • EVIDENCE</div>
  <h1>🌿 {APP_NAME}</h1>
  <p>{APP_SUBTITLE}</p>
</div>
""", unsafe_allow_html=True)

if page == "Recipe Transformation":
    st.header("Transform a recipe you already cook")
    st.markdown('<p class="section-note">Enter just the dish name to begin, or add ingredients and cooking method for a more precise analysis. The app will investigate traditional interpretations and suggest practical adaptations without pretending that every traditional claim is scientifically proven.</p>', unsafe_allow_html=True)
    with st.form("recipe_form"):
        c1, c2 = st.columns(2)
        with c1:
            dish = st.text_input("Dish name", placeholder="e.g. Shami Kebab")
            cuisine = st.text_input("Cuisine / family style", placeholder="e.g. Bengali, Awadhi, home-style")
            ingredients = st.text_area("Ingredients and quantities (optional)", height=190, placeholder="Add ingredients and quantities if you know them. You can leave this blank and let the app begin with the dish name.")
        with c2:
            method = st.text_area("How you cooked it", height=190, placeholder="Describe preparation, cooking time, oil quantity, frying / baking / grilling...")
            serving = st.text_input("Servings", placeholder="e.g. 4")
            goals = st.text_area("Preferences or practical goals (optional)", placeholder="Keep the original taste; reduce oil; easier digestion; vegetarian alternative...")
        traditions = st.multiselect("Traditional systems to compare", SYSTEMS, default=["Ayurveda", "Unani", "Traditional Chinese dietary therapy"])
        depth = st.selectbox("Research depth", DEPTHS, index=1)
        language = st.selectbox("Report language", ["English", "বাংলা (Bengali)"])
        submitted = st.form_submit_button("Research and transform my recipe", type="primary", use_container_width=True)

    if submitted:
        if not dish.strip():
            st.error("Please enter the dish name. Ingredients are optional.")
        else:
            openai_key = secret("OPENAI_API_KEY")
            gemini_key = secret("GEMINI_API_KEY") or secret("GOOGLE_API_KEY")
            if openai_key:
                provider, api_key = "OpenAI", openai_key
                model = secret("OPENAI_MODEL") or "gpt-5.4-mini"
            elif gemini_key:
                provider, api_key = "Gemini", gemini_key
                model = secret("GEMINI_MODEL") or "gemini-2.5-flash"
            else:
                st.error("AI key not configured. Add OPENAI_API_KEY or GEMINI_API_KEY to Streamlit Secrets.")
                st.info('Recommended OpenAI setup in Streamlit → App → Settings → Secrets:\n\nOPENAI_API_KEY = "your_openai_key_here"\nOPENAI_MODEL = "gpt-5.4-mini"')
                st.stop()

            data = {
                "dish": dish, "cuisine": cuisine, "ingredients": ingredients,
                "method": method, "servings": serving, "goals": goals,
                "traditions": traditions, "depth": depth, "language": language,
                "date": str(date.today()),
            }
            query = f"{dish} food history traditional recipe ingredients {', '.join(traditions)}"
            with st.spinner("Quickly checking scholarly, book and archival catalogues..."):
                sources = discover_sources(query)
            with st.spinner(f"Preparing your report with the faster, lower-cost {provider} model ({model})..."):
                try:
                    report = generate_report(data, sources, provider, api_key, model)
                    st.session_state["last_report"] = report
                    st.session_state["last_sources"] = sources
                    st.session_state["last_dish"] = dish
                    st.session_state["last_provider"] = provider
                    st.session_state["last_model"] = model
                    st.session_state["last_data"] = data
                except Exception as exc:
                    st.error(f"Report generation failed: {exc}")
                    st.error("Please check that the selected model is enabled for your API account and try again. Technical detail: " + str(exc))

    if st.session_state.get("last_report"):
        st.divider()
        st.subheader(f"Research report: {st.session_state.get('last_dish','Your recipe')}")
        st.caption(f"Generated with {st.session_state.get('last_provider','AI')} · {st.session_state.get('last_model','')}")
        st.warning("Research integrity note: source discovery records are not the same as verified full-text reading. Confirm historical details against the linked original sources.")
        st.markdown(st.session_state["last_report"])
        st.download_button("Download report (.md)", st.session_state["last_report"], file_name="traditional-kitchen-research.md", mime="text/markdown")

        st.divider()
        st.subheader("Continue with this recipe")
        st.caption("These options reuse the recipe details and research records already collected, so you do not need to submit the full research again.")
        followups = st.columns(3)
        followup_options = [
            ("recipe_card", "Create a recipe card", "Create a precise, easy-to-follow recipe card with ingredient quantities, servings, preparation, cooking steps, timing, substitutions and storage notes. Do not invent quantities where the user's ingredients are unknown; label typical quantities as a suggested version."),
            ("nutrition", "Estimate nutrition", "Estimate calories, protein, carbohydrates, total fat, saturated fat, fibre and sodium for the whole recipe and per serving. Show assumptions and calculation limitations. If ingredient quantities are missing, do not invent a numerical estimate; instead list the exact quantities needed."),
            ("low_oil", "Traditional low-oil version", "Create a practical lower-oil adaptation that preserves the dish's identity and flavour. Explain each change, quantities, cooking steps, the selected tradition's rationale and modern nutrition considerations. Do not imply the adaptation treats or prevents disease."),
        ]
        for col, (task_key, label, instruction) in zip(followups, followup_options):
            with col:
                if st.button(label, use_container_width=True, key=f"followup_{task_key}"):
                    saved_data = dict(st.session_state.get("last_data", {}))
                    saved_data["followup_task"] = instruction
                    provider = st.session_state.get("last_provider", "OpenAI")
                    follow_key = secret("OPENAI_API_KEY") if provider == "OpenAI" else (secret("GEMINI_API_KEY") or secret("GOOGLE_API_KEY"))
                    if not follow_key:
                        st.error("The configured AI API key is missing from Streamlit Secrets.")
                    else:
                        with st.spinner(f"Preparing {label.lower()}..."):
                            try:
                                result = generate_report(saved_data, st.session_state.get("last_sources", []), provider, follow_key, st.session_state.get("last_model", "gpt-5.4-mini"))
                                st.session_state["followup_result"] = result
                                st.session_state["followup_title"] = label
                                st.session_state["followup_key"] = task_key
                            except Exception as exc:
                                st.error(f"Could not create this item: {exc}")
        if st.session_state.get("followup_result"):
            st.markdown("---")
            st.subheader(st.session_state.get("followup_title", "Recipe follow-up"))
            st.markdown(st.session_state["followup_result"])
            st.download_button("Download this result (.md)", st.session_state["followup_result"], file_name=f"recipe-{st.session_state.get('followup_key','followup')}.md", mime="text/markdown", key="download_followup_result")

        with st.expander("Discovered source records"):
            for item in st.session_state.get("last_sources", []):
                st.markdown(f"**{item['title']}** ({item.get('year') or 'date not listed'})  \n{item.get('authors','')} · {item.get('journal','')} · {item.get('kind','')}")
                if item.get("url"):
                    st.markdown(f"[Open record]({item['url']})")
                st.divider()

elif page == "What Can I Cook? (Ingredients to Meals)":
    st.header("What can I cook with what I have?")
    st.caption("List the ingredients in your kitchen and choose a meal. Get simple ideas, a few optional additions and YouTube recipe links—without long research or history.")
    with st.form("ingredient_to_meal_form"):
        available = st.text_area(
            "What ingredients do you have?",
            height=140,
            placeholder="e.g. potatoes, eggs, onion, tomato, green chilli, rice, leftover chicken..."
        )
        meal_type = st.selectbox(
            "What would you like to make?",
            ["Breakfast", "Snacks", "Lunch", "Dinner", "Dessert", "Any meal"]
        )
        preferences = st.text_input(
            "Any preference? (optional)",
            placeholder="e.g. Bengali style, vegetarian, quick, less oil, no onion..."
        )
        default_language = st.session_state.get("last_data", {}).get("language", "English")
        meal_language = st.selectbox(
            "Suggestion language",
            ["English", "বাংলা (Bengali)"],
            index=1 if "বাংলা" in default_language else 0,
            key="meal_suggestion_language"
        )
        suggest = st.form_submit_button("Suggest dishes", type="primary", use_container_width=True)

    if suggest:
        if not available.strip():
            st.error("Please list at least one ingredient you have.")
        else:
            openai_key = secret("OPENAI_API_KEY")
            gemini_key = secret("GEMINI_API_KEY") or secret("GOOGLE_API_KEY")
            if openai_key:
                provider, api_key = "OpenAI", openai_key
                model = secret("OPENAI_MODEL") or "gpt-5.4-mini"
            elif gemini_key:
                provider, api_key = "Gemini", gemini_key
                model = secret("GEMINI_MODEL") or "gemini-2.5-flash"
            else:
                st.error("AI key not configured. Add OPENAI_API_KEY or GEMINI_API_KEY to Streamlit Secrets.")
                st.stop()
            with st.spinner("Finding simple meal ideas..."):
                try:
                    ideas = generate_meal_ideas(available, meal_type, preferences, meal_language, provider, api_key, model)
                    st.session_state["meal_ideas"] = ideas
                    st.session_state["meal_ingredients"] = available
                    st.session_state["meal_type"] = meal_type
                    st.session_state["meal_language"] = meal_language
                except Exception as exc:
                    st.error(f"Could not generate suggestions: {exc}")

    if st.session_state.get("meal_ideas"):
        st.subheader(f"Meal ideas for {st.session_state.get('meal_type', 'your meal').lower()}")
        st.markdown(st.session_state["meal_ideas"])
        st.divider()
        st.markdown("**YouTube recipe videos**")
        # Offer video search links for the suggested dishes. A YouTube Data API key
        # enables direct video results; otherwise this opens a targeted YouTube search.
        yt_key = secret("YOUTUBE_API_KEY")
        base_query = st.session_state.get("meal_ingredients", "")
        if yt_key:
            videos = search_youtube_videos(f"{st.session_state.get('meal_type','')} recipe using {base_query}", yt_key)
        else:
            videos = search_youtube_videos(f"{st.session_state.get('meal_type','')} recipes using {base_query}")
        for video in videos:
            st.markdown(f"[{video['title']}]({video['url']})")
            if video.get("channel") and video["channel"] != "YouTube search":
                st.caption(video["channel"])
        if not yt_key:
            st.caption("These are targeted YouTube search links. Add YOUTUBE_API_KEY in Streamlit Secrets if you want the app to retrieve specific video results.")

elif page == "Food & Ingredient Research":
    st.header("Food and ingredient research")
    st.markdown("Investigate the history and traditional uses of an ingredient or dish. Results are discovery leads; the report must distinguish catalogue metadata from verified textual evidence.")
    with st.form("ingredient_form"):
        subject = st.text_input("Ingredient or food", placeholder="e.g. ginger, black pepper, chana dal, shami kebab")
        context = st.text_area("What would you like to investigate?", placeholder="Historical origins, trade routes, traditional uses, similar foods, regional variations...")
        selected = st.multiselect("Traditions", SYSTEMS, default=SYSTEMS[:4])
        lang = st.selectbox("Report language", ["English", "বাংলা (Bengali)"], key="research_language")
        go = st.form_submit_button("Find research records", type="primary")
    if go:
        if not subject.strip():
            st.error("Enter an ingredient or food name.")
        else:
            query = f"{subject} {context} history traditional food diet {' '.join(selected)}"
            with st.spinner("Searching scholarly and book catalogues..."):
                results = discover_sources(query)
            st.session_state["ingredient_sources"] = results
            st.session_state["ingredient_subject"] = subject
            st.session_state["ingredient_context"] = context
            st.session_state["ingredient_traditions"] = selected
            st.session_state["ingredient_language"] = lang
    if "ingredient_sources" in st.session_state:
        st.subheader(f"Discovery records for {st.session_state['ingredient_subject']}")
        if not st.session_state["ingredient_sources"]:
            st.info("No records were returned. Try broader or alternate spelling.")
        for item in st.session_state["ingredient_sources"]:
            st.markdown(f"**{item['title']}**  \n{item.get('authors','')} · {item.get('year','')} · {item.get('journal','')}")
            if item.get("url"):
                st.markdown(f"[Open source record]({item['url']})")
            st.caption(item.get("kind", "Discovery record"))
            st.divider()
        st.caption("This first version displays discovery records. It does not claim to have retrieved or read the full contents of these publications.")

else:
    st.header("About Traditional Kitchen Intelligence")
    st.markdown("""
**Purpose:** help people understand and adapt the food they already cook, while exploring culinary history and traditional dietary knowledge across cultures.

**Planned knowledge areas**
- Ayurveda, Unani, Siddha, Chinese and Tibetan dietary traditions.
- Historical Greek, Persian and Mediterranean food traditions.
- Regional Indian foodways, including Bengali and other home cuisines.
- Dish genealogy, ingredient history, trade and cultural exchange.
- Modern nutrition, food safety and evidence appraisal.

**Research standards**
- Historical facts must be distinguished from legends and later retellings.
- Traditional classifications must be attributed to their own systems.
- Similar dishes are not assumed to have identical origins or medicinal purposes.
- Modern health claims require appropriate scientific evidence.
- The app is educational and culinary, not a medical diagnosis or treatment service.
""")
    st.info("This is an early foundation. Full-text source retrieval, stronger historical source verification, nutrition calculations and richer comparative food databases are planned next.")

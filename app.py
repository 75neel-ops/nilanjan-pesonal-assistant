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

def search_food_news(query: str, limit: int = 8) -> list[dict]:
    data = safe_get("https://api.gdeltproject.org/api/v2/doc/doc", {
        "query": f'"{query}" (food OR cuisine OR culinary OR recipe OR restaurant)',
        "mode": "ArtList", "format": "json", "maxrecords": limit,
        "sort": "HybridRel", "timespan": "20y",
    })
    results = []
    for item in data.get("articles", []):
        url = item.get("url", "")
        if not url:
            continue
        results.append({
            "title": item.get("title", "News article"),
            "year": (item.get("seendate") or "")[:4],
            "authors": item.get("domain", ""),
            "journal": item.get("sourceCountry", ""),
            "url": url,
            "kind": "Newspaper / news discovery record",
        })
    return results


def discover_food_history_sources(subject: str) -> list[dict]:
    queries = [
        f"{subject} history origin culinary history",
        f"{subject} historical cookbook food culture",
    ]
    gathered = []
    searchers = []
    for query in queries:
        searchers.extend([
            (search_openalex, query),
            (search_crossref, query),
            (search_books, query),
            (search_archive, query),
            (search_food_news, query),
        ])
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(fn, query) for fn, query in searchers]
        for future in as_completed(futures, timeout=18):
            try:
                gathered.extend(future.result())
            except Exception:
                continue
    unique = {}
    for item in gathered:
        key = re.sub(r"\\W+", "", item.get("title", "").lower())
        if key and key not in unique:
            unique[key] = item
    return list(unique.values())[:45]




def discover_dish_story_sources(subject: str) -> list[dict]:
    """Search several independent scholarly, book, archive and news catalogues."""
    themes = [
        "folklore legends myths oral traditions",
        "rituals festivals religious traditions food customs",
        "superstitions beliefs taboos omens",
        "chef interview personal story signature dish",
        "historical anecdote famous meal royal kitchen",
        "family memories migration foodways anthropology",
        "jokes humour sayings proverbs",
        "misconceptions myths origin claims",
        "literature travel writing cultural memory",
        "international variations similar dishes cultural exchange",
    ]
    queries = [f'"{subject}" {theme}' for theme in themes]
    gathered = []
    searchers = (search_openalex, search_crossref, search_books, search_archive, search_food_news)
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = []
        for query in queries:
            for fn in searchers:
                futures.append(pool.submit(fn, query, 4))
        for future in as_completed(futures, timeout=35):
            try:
                gathered.extend(future.result())
            except Exception:
                continue
    unique = {}
    for item in gathered:
        title = re.sub(r"\W+", "", item.get("title", "").lower())
        url = item.get("url", "")
        key = title or url
        if key and key not in unique:
            unique[key] = item
    return list(unique.values())[:70]


def generate_dish_stories_article(subject: str, scope: str, depth: str, language: str,
                                  sources: list[dict], provider: str, api_key: str, model: str) -> str:
    if "বাংলা" in language or "Bengali" in language:
        language_rule = "Write the complete article in fluent, natural Bengali using Bengali script. Keep original titles, names and quotations in their original language when needed, with Bengali explanation."
    else:
        language_rule = "Write the complete article in English."

    depth_rule = {
        "Quick Discovery": "Write a focused but genuinely researched overview. Cover the strongest available stories across the relevant categories.",
        "Standard Research": "Write a substantial, detailed, chapter-based cultural feature with broad international coverage.",
        "Deep Cultural Research": "Write an extensive, book-chapter-quality investigation. Explore all relevant categories in depth, compare countries and communities, explain disagreements, and do not impose a fixed word limit. Length must follow the evidence and subject, not an arbitrary cap.",
    }.get(depth, "Write a substantial, detailed, chapter-based cultural feature.")

    prompt = f"""
You are a food historian, culinary anthropologist, folklorist, oral-history researcher, journalist and cultural historian.
Investigate the stories and human experiences connected with this dish: {subject}
Additional scope, region or angle: {scope or "Worldwide; investigate relevant cultures and countries without assuming a single origin."}
Research depth: {depth}
{depth_rule}
{language_rule}

PURPOSE
Create a compelling, readable, richly descriptive article about what people around the world have told, believed, remembered, celebrated, joked about and experienced through this dish. This is NOT a recipe article and NOT merely a chronology of the dish's origin.

RESEARCH DIMENSIONS — investigate every relevant dimension:
1. Historical stories and documented events: memorable meals, royal or court kitchens, wartime food stories, migration, trade, restaurants, public events and unexpected incidents.
2. Folktales, legends and oral traditions: stories passed between generations, regional myths, origin legends and symbolic narratives.
3. Chefs' narrations: named chefs' documented interviews, memoirs, cookbooks, public talks, signature interpretations and personal relationships with the dish.
4. Real-life anecdotes: verifiable incidents involving cooks, diners, restaurants, families, communities or notable people.
5. Jokes and humour: documented food jokes, comic anecdotes, proverbs, sayings, wordplay and cultural humour. Do not invent a joke and claim it is traditional or famous.
6. Rituals and ceremonies: weddings, funerals, births, harvests, religious observances, festivals, hospitality and rites of passage.
7. Superstitions and beliefs: lucky/unlucky associations, taboos, omens, protective beliefs and food-related customs, with the community and region clearly identified.
8. Misconceptions and myths: popular stories, disputed claims and misunderstandings, assessed against available evidence.
9. Royal, literary and celebrity connections: documented associations with rulers, writers, artists, performers, public figures and historical personalities.
10. Family memories and social history: childhood memories, family recipes, intergenerational knowledge, migration, identity, class, labour and community belonging where evidence supports it.
11. International connections: similar dishes, parallel traditions, cultural borrowing, diaspora adaptations and competing claims. Similarity alone does not prove shared origin.
12. Strange and extraordinary accounts: unusual customs, competitions, records and remarkable food-related events, only when credible sources support them.

ARTICLE STRUCTURE
- A compelling title and opening scene or narrative.
- Explain why this dish has become culturally meaningful.
- The historical backdrop: only as much origin/history as needed to understand the stories.
- The stories, legends and memories, organised by theme and geography rather than as a disconnected list.
- Dedicated sections for chefs' voices, rituals, beliefs, humour and misconceptions.
- A world tour: how different countries and communities have their own stories around this dish.
- A section titled "What is documented, what is folklore, and what remains uncertain".
- A concluding reflection on what the dish reveals about human life and culture.
- An annotated source guide with working links from the supplied records where available.
- Suggested further research questions where important evidence is missing.

NON-NEGOTIABLE INTEGRITY RULES
- Never invent historical events, named people, chef quotations, jokes, folktales, rituals, superstitions, dates, places, citations, book contents or URLs.
- Clearly label each item as one of: documented historical event; reported anecdote; oral tradition/folklore; religious or cultural practice; popular belief/superstition; disputed claim; or unverified story.
- State the country, region and community for cultural practices. Never imply that an entire country or religion shares one belief when it is regional or limited to a group.
- Do not present folklore as factual history. Explain who records or transmits it when known.
- Do not present a chef's paraphrased view as a direct quotation. Use quotation marks only for exact, traceable wording.
- Do not invent jokes or attribute anonymous humour to a named culture, person or publication.
- Treat news search results and catalogue entries as discovery leads, not proof that the full article/book has been read. Never pretend to have read a source when only its metadata is supplied.
- Prefer primary sources, recorded interviews, archival records, original cookbooks, ethnographies, academic research and reputable journalism.
- If sources disagree, explain the disagreement and identify the evidence on each side.
- Give a confidence label for significant claims: High (strong primary or multiple independent sources), Moderate (credible but incomplete evidence), Low (single/indirect evidence), or Folklore/Unverified (tradition or story not established as fact).
- If a category has no reliable evidence, say so plainly. Do not fill gaps with fabricated material.
- Separate an absence of discovered evidence from proof that a story never existed.
- Use source links inline where supplied. Never fabricate page numbers or bibliographic details.

STYLE
Write like an engaging, deeply researched cultural-history book chapter: vivid but responsible, narrative rather than a short Q&A, with context, transitions, comparisons and thoughtful interpretation. Avoid repetitive filler and avoid reducing the whole report to bullet points. There is no fixed word limit in Deep Cultural Research.

DISCOVERY RECORDS (catalogue/search metadata only; not verified full-text reading):
{json.dumps(sources, ensure_ascii=False, indent=2)}
"""
    if provider == "OpenAI":
        client = OpenAI(api_key=api_key)
        response = client.responses.create(model=model, input=prompt)
        return response.output_text or "No article was returned. Please try again."
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model, contents=prompt,
        config=types.GenerateContentConfig(temperature=0.35),
    )
    return response.text or "No article was returned. Please try again."


def generate_food_history_article(subject: str, scope: str, language: str, sources: list[dict], provider: str, api_key: str, model: str) -> str:
    if "বাংলা" in language or "Bengali" in language:
        language_rule = "Write the entire article in fluent, polished Bengali using Bengali script. Preserve original titles, proper names and technical terms where useful, explaining them in Bengali."
    else:
        language_rule = "Write the entire article in English."
    prompt = f"""
You are a multidisciplinary food historian, culinary anthropologist, historian of material culture, archival researcher and food studies scholar.
Write a deeply researched, substantial, readable article about: {subject}
Research scope supplied by the user: {scope or "Comprehensive history and cultural study."}
{language_rule}

LENGTH: There is NO FIXED WORD LIMIT. Do not compress this into a short summary. Write as long as the subject genuinely requires for a thorough, coherent, richly detailed article. Avoid padding and repetition, but do not omit important areas merely to be brief.

CRITICAL RESEARCH INTEGRITY:
- Never invent a single discoverer, inventor, origin date, first written mention, quotation, royal preference, chef association, religious rule or historical anecdote.
- Foods usually evolve over time and across communities. If there is no identifiable inventor, explain that and describe the best-supported account of gradual development.
- Distinguish earliest surviving written evidence from the actual invention/origin; an earlier text may use another name or describe a related preparation, not necessarily the exact modern dish.
- Distinguish documented evidence, scholarly interpretations, plausible hypotheses, oral traditions, legends and popular claims.
- The records below are search-discovery metadata, not verified full-text reading. Do not pretend to have opened or read a book/article from its catalogue record. Use source titles as research leads and clearly identify what needs checking in the original.
- Do not fabricate citations, page numbers, manuscript names, quotations, URLs, dates or bibliographic details. Cite/link only supplied records when relevant and describe their limitations.
- If evidence is unavailable, say so clearly and explain what kind of source could establish the claim.
- Be especially careful with claims about famous people liking a dish, named chefs making signature versions, and religious origins.

ARTICLE PLAN (use all relevant sections; combine or omit only when genuinely irrelevant):
1. Engaging title, short standfirst and a clear introduction.
2. What the food or cuisine is: definitions, forms and boundaries.
3. Origin and historical development: regions, periods, trade, migration, environment and social context.
4. Who discovered, invented or first documented it? Explain whether a single creator is knowable, and distinguish invention from earliest evidence.
5. Earliest textual and material evidence: oldest known texts, manuscripts, cookbooks, travel accounts, court records, dictionaries, inscriptions or archaeological evidence; discuss alternative names and uncertainty.
6. Etymology and naming: meaning, language roots, earliest known names, regional names, spelling variants and why names changed.
7. Ingredients and technique: historical ingredients, local ecology, substitutions, cooking technology and how recipes changed.
8. Regional varieties: names, distinctive ingredients, techniques, textures, serving customs and identity in different regions.
9. Similar foods in other countries: genuine similarities, differences, possible contact or independent development; do not assume common origin from resemblance alone.
10. Religious, ritual and cultural connections: festivals, fasting, feasting, community identity, caste/class/gender or courtly contexts where evidence supports discussion; avoid generalisations.
11. Literature, stories and popular memory: novels, poems, folklore, travel writing, films, songs and documented anecdotes. Do not invent quotations.
12. Historical personalities: rulers, writers, artists, travellers or other notable people associated with the food, only where reliable documentation exists.
13. Chefs and modern culinary signatures: named chefs, restaurants, cookbooks and contemporary reinterpretations, with dates and evidence where possible.
14. Modern evolution: industrialisation, migration, restaurant culture, globalisation, health trends, vegetarian/vegan adaptations and contemporary forms.
15. Culinary and social significance today, contested origin narratives and what remains uncertain.
16. A concluding synthesis.
17. Further research questions and a carefully annotated source guide.

Write in the style of a well-researched popular academic book chapter: connected narrative, detailed context, examples, clear distinctions, and no bullet-only shortcut. Tables may help for regional names or chronology, but explain them in prose too.

DISCOVERY RECORDS (metadata only; not proof of full-text contents):
{json.dumps(sources, ensure_ascii=False, indent=2)}
"""
    if provider == "OpenAI":
        client = OpenAI(api_key=api_key)
        response = client.responses.create(model=model, input=prompt)
        return response.output_text or "No article was returned. Please try again."
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model, contents=prompt,
        config=types.GenerateContentConfig(temperature=0.35),
    )
    return response.text or "No article was returned. Please try again."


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
        "Food History & Culinary Research",
        "Dish Stories & Cultural Folklore",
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

elif page == "Food History & Culinary Research":
    st.header("Food History & Culinary Research")
    st.caption("Enter a dish, ingredient or cuisine. The app will build a long-form historical and cultural article, with no fixed word limit.")
    with st.form("food_history_form"):
        subject = st.text_input("Food, dish or cuisine", placeholder="e.g. Biryani, Shami Kebab, Bengali cuisine, sourdough bread...")
        scope = st.text_area(
            "Any particular angle? (optional)",
            placeholder="e.g. focus on Bengal, earliest written references, religious festivals, regional names, international comparisons...",
            height=100,
        )
        hist_language = st.selectbox("Article language", ["English", "বাংলা (Bengali)"], key="food_history_language")
        research_button = st.form_submit_button("Research and write full article", type="primary", use_container_width=True)

    if research_button:
        if not subject.strip():
            st.error("Please enter a food, dish or cuisine name.")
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
            with st.spinner("Searching scholarly works, books, digitised archives and newspaper records..."):
                sources = discover_food_history_sources(subject)
            st.session_state["food_history_sources"] = sources
            st.session_state["food_history_subject"] = subject
            with st.spinner(f"Writing the full historical article with {provider} ({model})..."):
                try:
                    article = generate_food_history_article(subject, scope, hist_language, sources, provider, api_key, model)
                    st.session_state["food_history_article"] = article
                    st.session_state["food_history_language"] = hist_language
                    st.session_state["food_history_model"] = model
                except Exception as exc:
                    st.error(f"Article generation failed: {exc}")

    if st.session_state.get("food_history_article"):
        st.divider()
        st.subheader(st.session_state.get("food_history_subject", "Food history article"))
        st.caption(f"Generated with {st.session_state.get('food_history_model', 'AI')} · {st.session_state.get('food_history_language', 'English')}")
        st.warning("Research note: catalogue and search records are discovery leads, not proof of full-text reading. Historical claims, earliest mentions and personal anecdotes must be checked against the original sources.")
        st.markdown(st.session_state["food_history_article"])
        st.download_button(
            "Download full article (.md)",
            st.session_state["food_history_article"],
            file_name="food-history-research-article.md",
            mime="text/markdown",
            key="download_food_history_article",
        )
        with st.expander("Research discovery records"):
            for item in st.session_state.get("food_history_sources", []):
                st.markdown(f"**{item['title']}** ({item.get('year') or 'date not listed'})  \\n{item.get('authors','')} · {item.get('journal','')} · {item.get('kind','')}")
                if item.get("url"):
                    st.markdown(f"[Open record]({item['url']})")
                st.divider()

elif page == "Dish Stories & Cultural Folklore":
    st.header("Dish Stories & Cultural Folklore")
    st.markdown("Explore the legends, jokes, real-life incidents, chef stories, rituals, superstitions and cultural memories connected with a dish across the world.")
    with st.form("dish_stories_form"):
        story_subject = st.text_input(
            "Dish name",
            placeholder="e.g. Biryani, Ramen, Pizza, Mishti Doi, Paella..."
        )
        story_scope = st.text_area(
            "Region, culture or particular angle (optional)",
            placeholder="e.g. worldwide, Bengal, wedding rituals, chef stories, folklore, unusual historical incidents...",
            height=100,
        )
        story_depth = st.selectbox(
            "Research depth",
            ["Quick Discovery", "Standard Research", "Deep Cultural Research"],
            index=2,
            key="dish_stories_depth",
        )
        story_language = st.selectbox(
            "Article language",
            ["English", "বাংলা (Bengali)"],
            key="dish_stories_language",
        )
        story_submit = st.form_submit_button(
            "Discover stories and write full article",
            type="primary",
            use_container_width=True,
        )

    if story_submit:
        if not story_subject.strip():
            st.error("Please enter a dish name.")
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

            # Store submitted values under result-state keys. Do not assign to the
            # widget keys used by the selectboxes above; Streamlit forbids that
            # after those widgets have been instantiated in the current run.
            st.session_state["dish_stories_subject"] = story_subject
            st.session_state["dish_stories_scope"] = story_scope
            st.session_state["dish_stories_selected_depth"] = story_depth
            st.session_state["dish_stories_selected_language"] = story_language
            with st.spinner("Searching scholarly works, books, digitised archives and international news records across story themes..."):
                sources = discover_dish_story_sources(story_subject)
            st.session_state["dish_stories_sources"] = sources
            with st.spinner(f"Writing your cultural research article with {provider} ({model})..."):
                try:
                    article = generate_dish_stories_article(
                        story_subject, story_scope, story_depth, story_language,
                        sources, provider, api_key, model
                    )
                    st.session_state["dish_stories_article"] = article
                    st.session_state["dish_stories_model"] = model
                    st.session_state["dish_stories_provider"] = provider
                except Exception as exc:
                    st.error(f"Story research failed: {exc}")

    if st.session_state.get("dish_stories_article"):
        st.divider()
        st.subheader(f"Stories surrounding {st.session_state.get('dish_stories_subject', 'this dish')}")
        st.caption(
            f"{st.session_state.get('dish_stories_selected_depth', 'Deep Cultural Research')} · "
            f"{st.session_state.get('dish_stories_provider', 'AI')} · "
            f"{st.session_state.get('dish_stories_model', '')} · "
            f"{st.session_state.get('dish_stories_selected_language', 'English')}"
        )
        st.warning(
            "Research integrity: documented events, reported anecdotes, folklore, beliefs and disputed claims are labelled separately. "
            "Catalogue records are discovery leads, not proof of full-text reading. Check original sources before treating a story as established fact."
        )
        st.markdown(st.session_state["dish_stories_article"])
        st.download_button(
            "Download full cultural article (.md)",
            st.session_state["dish_stories_article"],
            file_name="dish-stories-cultural-folklore.md",
            mime="text/markdown",
            key="download_dish_stories_article",
        )
        with st.expander("Research discovery records"):
            records = st.session_state.get("dish_stories_sources", [])
            if not records:
                st.info("No catalogue records were returned for this search. The article should state evidence gaps rather than invent stories.")
            for item in records:
                st.markdown(
                    f"**{item['title']}** ({item.get('year') or 'date not listed'})  \n"
                    f"{item.get('authors','')} · {item.get('journal','')} · {item.get('kind','')}"
                )
                if item.get("url"):
                    st.markdown(f"[Open record]({item['url']})")
                st.divider()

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

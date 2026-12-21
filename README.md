# Traditional Kitchen Intelligence

Ancient Food Wisdom Meets Modern Nutrition.

A Streamlit research-led cooking companion that helps users investigate everyday recipes through traditional food systems, culinary history, comparative foodways and modern nutrition.

## Run locally
1. Install Python 3.11 or newer.
2. Install dependencies: `pip install -r requirements.txt`
3. Set `GEMINI_API_KEY` as an environment variable or Streamlit secret.
4. Run: `streamlit run app.py`

## Streamlit Cloud
Deploy this repository with `app.py` as the main file. Add the following under App → Settings → Secrets:

```toml
OPENAI_API_KEY = "your OpenAI API key"
OPENAI_MODEL = "gpt-5.5"

# Optional Gemini fallback
# GEMINI_API_KEY = "your Gemini API key"
# GEMINI_MODEL = "gemini-2.5-flash"
```

## Research integrity
Search results are discovery metadata, not proof of full-text access. The app must distinguish historical evidence, traditional beliefs and modern scientific findings. It is educational and not a medical diagnosis or treatment tool.

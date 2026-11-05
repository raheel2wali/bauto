import json
import urllib.request
import urllib.error
import datetime

OLLAMA_BASE_URL = "http://localhost:11434"

def get_available_ollama_models():
    """Returns list of model names from local Ollama."""
    try:
        req = urllib.request.Request(f"{OLLAMA_BASE_URL}/api/tags")
        with urllib.request.urlopen(req, timeout=5) as res:
            data = json.loads(res.read().decode('utf-8'))
            return [m.get("name") for m in data.get("models", [])]
    except Exception:
        return []

def select_default_model(models):
    if not models:
        return "qwen3:8b"
    # Prefer qwen3:8b or gemma4:26b
    for pref in ["qwen3:8b", "gemma4:26b", "minimax-m3:cloud"]:
        if pref in models:
            return pref
    return models[0]

def query_ollama(prompt, page_context="", model=None, current_time=None):
    """
    Sends the user's native language prompt and current webpage content
    to local Ollama and returns the AI's response text.
    """
    if not model:
        models = get_available_ollama_models()
        model = select_default_model(models)

    now_str = current_time or datetime.datetime.now().strftime("%Y-%m-%d %I:%M %p")

    system_instruction = (
        "Aap BAuto AI browser assistant hain. "
        "User ne apni native zuban (Urdu / Roman Urdu / English / Hindi) mein request ya sawal poocha hai. "
        f"Abhi ka waqt hai: {now_str}.\n"
        "Aapko current webpage / browser tab ka data neeche diya gaya hai. "
        "Webpage data ko ghaur se parhein aur user ke sawal ka bilkul theek, sahi aur to-the-point jawab dein. "
        "Usi zuban mein jawab dein jisme user ne sawal poocha hai (jaise Roman Urdu ya Urdu). "
        "Agar email ka poocha gaya hai (jaise pichle 20 minute ki emails), to har email ka Sender, Subject aur Time clear bataiye."
    )

    full_prompt = (
        f"{system_instruction}\n\n"
        f"--- USER PROMPT ---\n{prompt}\n\n"
        f"--- WEBPAGE DATA / CONTEXT ---\n{page_context}\n\n"
        f"--- JAWAB ---"
    )

    payload = {
        "model": model,
        "prompt": full_prompt,
        "stream": False,
        "options": {
            "temperature": 0.2
        }
    }

    req = urllib.request.Request(
        f"{OLLAMA_BASE_URL}/api/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )

    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            res_data = json.loads(res.read().decode("utf-8"))
            return res_data.get("response", "").strip()
    except urllib.error.URLError as e:
        return f"Ollama connection error: {e}. Kripya check karein ke Ollama localhost:11434 par chal raha hai."
    except Exception as e:
        return f"Error querying Ollama: {str(e)}"

def query_gemini(prompt, page_context="", api_key=None, model="gemini-3.8-flash", current_time=None):
    """
    Sends the user's native language prompt and current webpage content
    to Google Gemini API and returns the AI's response text.
    """
    if not api_key:
        try:
            from db import get_setting
            api_key = get_setting("gemini_api_key")
        except Exception:
            pass

    if not api_key:
        return "Gemini API key nahi mili. Kripya Settings mein ja kar Google Gemini API key set karein."

    try:
        from google import genai
        client = genai.Client(api_key=api_key)

        now_str = current_time or datetime.datetime.now().strftime("%Y-%m-%d %I:%M %p")

        system_instruction = (
            "Aap BAuto AI browser assistant hain. "
            "User ne apni native zuban (Urdu / Roman Urdu / English / Hindi) mein request ya sawal poocha hai. "
            f"Abhi ka waqt hai: {now_str}.\n"
            "Aapko current webpage / browser tab ka data neeche diya gaya hai. "
            "Webpage data ko ghaur se parhein aur user ke sawal ka bilkul theek, sahi aur to-the-point jawab dein. "
            "Usi zuban mein jawab dein jisme user ne sawal poocha hai (jaise Roman Urdu ya Urdu). "
            "Agar email ka poocha gaya hai (jaise pichle 20 minute ki emails), to har email ka Sender, Subject aur Time clear bataiye."
        )

        full_content = (
            f"{system_instruction}\n\n"
            f"--- USER PROMPT ---\n{prompt}\n\n"
            f"--- WEBPAGE DATA / CONTEXT ---\n{page_context}\n\n"
            f"--- JAWAB ---"
        )

        res = client.models.generate_content(
            model=model,
            contents=full_content
        )
        return (res.text or "").strip()
    except Exception as e:
        return f"Gemini API Error: {str(e)}"

def query_ai(provider, prompt, page_context="", gemini_api_key=None, ollama_model=None):
    """
    Unified entry point: routes to either local Ollama or Google Gemini API.
    """
    if provider == "gemini":
        return query_gemini(prompt, page_context=page_context, api_key=gemini_api_key)
    return query_ollama(prompt, page_context=page_context, model=ollama_model)



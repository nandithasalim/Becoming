import logging

# Gemini's library warns on every reply that it skipped the model's "thinking" part.
# That's expected (we only want the text), so keep eval output readable.
logging.getLogger("google_genai").setLevel(logging.ERROR)

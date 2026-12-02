from os import getenv
from dotenv import load_dotenv
from openai import OpenAI
from .context_builder import build_analysis, build_chat, build_summary


class LlmClient:
    def __init__(self):
        load_dotenv()
        api_key = getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is required (set it in .env or the environment).")
        self.client = OpenAI(api_key=api_key, timeout=180)

    def analyze(self, user_input, chat_id, metrics):
        prompt = build_analysis(chat_id, metrics, user_input)
        response = self.client.responses.create(model="gpt-4.1", input=prompt)
        return response.output_text

    def chat(self, user_input, chat_id):
        prompt = build_chat(chat_id, user_input)
        response = self.client.responses.create(model="gpt-4.1", input=prompt)
        return response.output_text

    def summarize(self, chat_id):
        prompt = build_summary(chat_id)
        response = self.client.responses.create(model="gpt-4o-mini", input=prompt)
        return response.output_text

"""Optional paid adapter. Keep the endpoint explicit."""

import os

from dotenv import load_dotenv


class BudgetExceededError(RuntimeError):
    pass


def load_model_endpoint():
    load_dotenv()
    return "https://api.openai.com/v1", os.getenv("OPENAI_API_KEY")

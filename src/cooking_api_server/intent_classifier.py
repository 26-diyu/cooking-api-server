import re

import numpy as np
from enum import Enum
from typing import Optional, List, Dict
from pydantic import BaseModel, Field

from langchain_ollama import OllamaEmbeddings, ChatOllama
from langchain_core.prompts import ChatPromptTemplate


# -------------------------------------------------------------------
# 1. Define Intent Schema & Pydantic Model
# -------------------------------------------------------------------
class IntentEnum(str, Enum):
    GENERATE_RECIPE = "generate_recipe"
    IMPROVE_RECIPE = "improve_recipe"
    EXTRACT_INGREDIENTS = "extract_ingredients"
    UNKNOWN = "unknown"


class IntentClassification(BaseModel):
    intent: IntentEnum = Field(
        description="The classified intent of the user request."
    )
    confidence: float = Field(
        description="Confidence score between 0.0 and 1.0."
    )
    reasoning: Optional[str] = Field(
        default=None,
        description="Brief explanation for the classification."
    )


# -------------------------------------------------------------------
# Questions asked by the assistant
# -------------------------------------------------------------------
GREETING = ("Hi! Send me a YouTube cooking video link or click a recipe to get started. "
            "I can write the step by step recipe or just list the ingredients.")
SEND_LINK_PROMPT = "Send me a YouTube cooking video link to generate step by step recipe."
SEND_LINK_FOR_INGREDIENTS_PROMPT = "Send me a YouTube cooking video link to list the ingredients."
GENERATE_RECIPE_PROMPT = "Would you like to generate the step by step recipe?"
IMPROVE_RECIPE_PROMPT = "Would you like to improve the recipe?"
LIST_INGREDIENTS_PROMPT = "Would you like to list the ingredients for the recipe?"

# What the user wants when they simply agree
PROMPT_INTENTS = {
    SEND_LINK_PROMPT: IntentEnum.GENERATE_RECIPE,
    SEND_LINK_FOR_INGREDIENTS_PROMPT: IntentEnum.EXTRACT_INGREDIENTS,
    GENERATE_RECIPE_PROMPT: IntentEnum.GENERATE_RECIPE,
    IMPROVE_RECIPE_PROMPT: IntentEnum.IMPROVE_RECIPE,
    LIST_INGREDIENTS_PROMPT: IntentEnum.EXTRACT_INGREDIENTS,
}

URL_PATTERN = re.compile(r"\S*(?:youtu\.be|youtube\.com)\S*")
AGREEMENT = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "please", "absolutely", "definitely", "try", "go"}
REFUSAL = {"no", "nope", "nah", "not"}
FILLER = {"i", "would", "like", "love", "to", "do", "it", "that", "this", "ahead", "again", "thanks", "thank", "you",
          "course", "of", "great", "lets", "let's", "now"}


# -------------------------------------------------------------------
# 2. Hybrid Intent Classifier Implementation
# -------------------------------------------------------------------
class HybridIntentClassifier:
    def __init__(
            self,
            model_name: str = "llama3.2",
            embedding_model_name: str = "mxbai-embed-large",
            similarity_threshold: float = 0.85
    ):
        self.similarity_threshold = similarity_threshold

        # Initialize Embeddings & LLM via LangChain Ollama integration
        self.embeddings = OllamaEmbeddings(model=embedding_model_name)

        # Setup structured output model
        llm = ChatOllama(model=model_name, temperature=0.0)
        self.structured_llm = llm.with_structured_output(IntentClassification)

        # Reference dataset for Vector Search Layer: the user's own words, without links
        self.reference_examples: Dict[IntentEnum, List[str]] = {
            IntentEnum.GENERATE_RECIPE: [
                "Generate the recipe",
                "Could you please generate a recipe out of this youtube video?",
                "Write down the step by step recipe",
                "Give me the cooking instructions",
                "How do I make this dish?",
                "I want the steps",
            ],
            IntentEnum.IMPROVE_RECIPE: [
                "Improve the recipe",
                "Yes, please improve the recipe",
                "Could you make the recipe better?",
            ],
            IntentEnum.EXTRACT_INGREDIENTS: [
                "List the ingredients",
                "Yes, please list the ingredients",
                "Which ingredients are needed for this video?",
                "Just the ingredients",
                "Make a shopping list",
                "What do I have to buy?",
            ]
        }

        # Pre-compute and cache vector embeddings for reference dataset
        self.example_embeddings = self._index_reference_examples()

    def _index_reference_examples(self) -> List[dict]:
        """Encodes all pre-defined reference queries into vector space."""
        indexed = []
        for intent, phrases in self.reference_examples.items():
            for phrase in phrases:
                vector = self.embeddings.embed_query(phrase)
                indexed.append({
                    "intent": intent,
                    "phrase": phrase,
                    "vector": np.array(vector, dtype=np.float32)
                })
        return indexed

    def _cosine_similarity(self, vec_a: np.ndarray, vec_b: np.ndarray) -> float:
        """Calculates vector cosine similarity."""
        return float(np.dot(vec_a, vec_b) / (np.linalg.norm(vec_a) * np.linalg.norm(vec_b)))

    def _classify_via_vector_search(self, user_query: str) -> Optional[IntentClassification]:
        """Layer 1: Fast Vector Similarity Check"""
        query_vector = np.array(self.embeddings.embed_query(user_query), dtype=np.float32)

        best_match = None
        highest_sim = -1.0

        for item in self.example_embeddings:
            sim = self._cosine_similarity(query_vector, item["vector"])
            if sim > highest_sim:
                highest_sim = sim
                best_match = item["intent"]

        # If similarity meets high confidence threshold, bypass LLM
        if highest_sim >= self.similarity_threshold and best_match:
            return IntentClassification(
                intent=best_match,
                confidence=round(highest_sim, 2),
                reasoning=f"Matched via fast vector search (similarity: {round(highest_sim, 2)})"
            )

        return None

    def _classify_via_llm(self, user_message: str, previous_message: str) -> IntentClassification:
        """Layer 2: Fallback to LLM Structured Output"""
        prompt = ChatPromptTemplate.from_messages([
            (
                "system",
                "You are an expert NLP classifier for a cooking application.\n"
                "Determine what the user wants from their reply to the assistant.\n\n"
                "- generate_recipe: User wants step-by-step instructions or cooking methods.\n"
                "- improve_recipe: User wants to improve the generated recipe.\n"
                "- extract_ingredients: User only wants the list of components, shopping list, or items needed.\n"
                "- unknown: Use this if the reply is a greeting, declines, or is unrelated to cooking or recipes."
            ),
            ("user", "Assistant: {previous_message}\nUser: {user_message}")
        ])

        chain = prompt | self.structured_llm
        return chain.invoke({"previous_message": previous_message, "user_message": user_message})

    def classify(self, user_message: str, previous_message: str = "") -> IntentClassification:
        """
        Runs the hybrid classification pipeline.

        The user's own words decide. The assistant's previous message only matters
        for replies that depend on it, such as "yes" or a link without any text.
        """
        def result(intent, reasoning):
            return IntentClassification(intent=intent, confidence=1.0, reasoning=reasoning)

        has_link = URL_PATTERN.search(user_message) is not None
        text = URL_PATTERN.sub(" ", user_message).strip()
        words = set(re.findall(r"[a-z']+", text.lower()))
        if previous_message == SEND_LINK_FOR_INGREDIENTS_PROMPT:
            link_intent = IntentEnum.EXTRACT_INGREDIENTS
        else:
            link_intent = IntentEnum.GENERATE_RECIPE

        # 1. Replies without a request of their own
        if words <= AGREEMENT | REFUSAL | FILLER:
            if has_link:
                return result(link_intent, "Link without a request")
            if words & AGREEMENT and not words & REFUSAL:
                return result(PROMPT_INTENTS.get(previous_message, IntentEnum.UNKNOWN), "Agreed to the question")
            return result(IntentEnum.UNKNOWN, "No request")

        # 2. Embeddings
        fast_result = self._classify_via_vector_search(text)
        if fast_result:
            return fast_result

        # 3. Structured LLM Inference
        llm_result = self._classify_via_llm(text, previous_message)
        if has_link and (llm_result is None or llm_result.intent == IntentEnum.UNKNOWN):
            return result(link_intent, "Link with an unclear request")
        return llm_result or result(IntentEnum.UNKNOWN, "No answer from the LLM")


# -------------------------------------------------------------------
# 3. Test Cases & Usage
# -------------------------------------------------------------------
if __name__ == "__main__":
    classifier = HybridIntentClassifier()

    test_queries = [
        (GREETING, "https://www.youtube.com/watch?v=TwrsUrYiRsA"),
        (GREETING, "What ingredients do I need for https://www.youtube.com/watch?v=TwrsUrYiRsA"),
        (LIST_INGREDIENTS_PROMPT, "Yes, I would like to"),
        (IMPROVE_RECIPE_PROMPT, "Could you please extract the ingredients?"),
    ]

    for previous, query in test_queries:
        print(f"\nAssistant: '{previous}'\nUser: '{query}'")
        result = classifier.classify(query, previous)
        print(f"-> Intent:     {result.intent.value}")
        print(f"-> Confidence: {result.confidence}")
        print(f"-> Reasoning:  {result.reasoning}")
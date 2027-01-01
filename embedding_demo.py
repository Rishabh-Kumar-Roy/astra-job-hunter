
import requests
import numpy as np


def get_embedding(text):
    response = requests.post(
        "http://localhost:11434/api/embed",
        json={
            "model": "all-minilm",
            "input": text
        }
    )

    response.raise_for_status()
    return response.json()["embeddings"][0]


sentence1 = "I build applications using large language models."
sentence2 = "I develop software powered by LLMs."
sentence3 = "I enjoy cooking delicious food."


embedding1 = get_embedding(sentence1)
embedding2 = get_embedding(sentence2)
embedding3 = get_embedding(sentence3)


def calculate_similarity(vector1, vector2):

    similarity = np.dot(vector1, vector2) / (
        np.linalg.norm(vector1) * np.linalg.norm(vector2)
    )

    return similarity


print("Sentence 1 vs Sentence 2:",
      calculate_similarity(embedding1, embedding2))

print("Sentence 1 vs Sentence 3:",
      calculate_similarity(embedding1, embedding3))

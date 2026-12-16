"""Text -> numbers."""
from sklearn.feature_extraction.text import TfidfVectorizer


def build_tfidf() -> TfidfVectorizer:
    """TF-IDF with single words and word pairs. Used by the baseline model."""
    return TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True)


def embed_texts(texts, model_name="paraphrase-multilingual-MiniLM-L12-v2"):
    """Optional: sentence embeddings for the comparison model (needs sentence-transformers)."""
    from sentence_transformers import SentenceTransformer   # imported here so the rest works without it
    return SentenceTransformer(model_name).encode(list(texts), show_progress_bar=True)

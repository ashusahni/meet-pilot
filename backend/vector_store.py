"""
vector_store.py — ChromaDB wrapper for organizational memory.
Handles: Déjà Vu searches, Pre-Meeting Briefing retrieval,
and post-meeting storage.
"""

import chromadb
from chromadb.config import Settings
import time
import json


class VectorStore:
    def __init__(self, persist_dir: str = "./chroma_data"):
        self.client = chromadb.Client(
            Settings(
                anonymized_telemetry=False,
                persist_directory=persist_dir,
                is_persistent=True,
            )
        )
        self.collection = self.client.get_or_create_collection(
            name="meeting_memory",
            metadata={"hnsw:space": "cosine"},
        )
        print(f"[VECTOR] Initialized. {self.collection.count()} chunks stored.")

    def search(self, query_text: str, n_results: int = 3) -> list:
        if self.collection.count() == 0:
            return []
        results = self.collection.query(query_texts=[query_text], n_results=n_results)
        matches = []
        if results and results["documents"]:
            for i, doc in enumerate(results["documents"][0]):
                matches.append(
                    {
                        "text": doc,
                        "metadata": results["metadatas"][0][i]
                        if results["metadatas"]
                        else {},
                        "distance": results["distances"][0][i]
                        if results["distances"]
                        else 1.0,
                        "similarity": 1
                        - (results["distances"][0][i] if results["distances"] else 1.0),
                    }
                )
        return matches

    def add_meeting_chunks(self, chunks: list):
        if not chunks:
            return

        ids = []
        documents = []
        metadatas = []

        for i, c in enumerate(chunks):
            # Generate unique ID
            chunk_id = c.get("id", f"chunk_{int(time.time())}_{i}")
            ids.append(chunk_id)

            # Extract text
            documents.append(c["text"])

            # Clean metadata: only keep str, int, float, bool values
            # Skip "text" and "id" keys since they're handled separately
            clean_meta = {}
            for key, value in c.items():
                if key in ("text", "id"):
                    continue
                # If value is a dict (nested metadata), flatten it
                if isinstance(value, dict):
                    for sub_key, sub_value in value.items():
                        if isinstance(sub_value, (str, int, float, bool)):
                            clean_meta[sub_key] = sub_value
                        else:
                            clean_meta[sub_key] = str(sub_value)
                elif isinstance(value, (str, int, float, bool)):
                    clean_meta[key] = value
                else:
                    clean_meta[key] = str(value)

            metadatas.append(clean_meta)

        self.collection.upsert(ids=ids, documents=documents, metadatas=metadatas)
        print(f"[VECTOR] Upserted {len(chunks)} chunks to memory.")

    def search_by_meeting_name(self, meeting_name: str, n_results: int = 5) -> list:
        if self.collection.count() == 0:
            return []
        results = self.collection.query(query_texts=[meeting_name], n_results=n_results)
        matches = []
        if results and results["documents"]:
            for i, doc in enumerate(results["documents"][0]):
                matches.append(
                    {
                        "text": doc,
                        "metadata": results["metadatas"][0][i]
                        if results["metadatas"]
                        else {},
                    }
                )
        return matches

    def get_total_chunks(self) -> int:
        return self.collection.count()


def load_seed_data(vector_store: VectorStore):
    seed_meetings = [
        {
            "text": "Team discussed vendor options for analytics integration. Priya presented three vendors: Vendor A at 2 lakh per month, Vendor B at 3.2 lakh per month, Vendor C at 5 lakh per month. After debate on feature-to-cost ratio, the team decided to go with Vendor B. Priya was assigned to complete a detailed feature comparison by February 21.",
            "meeting_name": "Weekly Product Sync",
            "date": "2026-02-14",
            "participants": "Priya, Amit, Sarah, Rahul",
            "decisions": "Go with Vendor B at 3.2L/month",
            "owners": "Priya",
            "status": "Feature comparison overdue",
        },
        {
            "text": "Budget discussion for Q3 marketing campaign. Amit proposed 5 lakh total budget with 60 percent on digital and 40 percent on events. Sarah raised concern about event ROI from Q2 data. Decision: Allocate 5 lakh but start with digital-only phase for first month, evaluate performance, then decide on events.",
            "meeting_name": "Q3 Planning",
            "date": "2026-02-20",
            "participants": "Amit, Sarah, Rahul",
            "decisions": "5L budget, digital-first approach, evaluate after 1 month",
            "owners": "Amit",
            "status": "Digital campaign launched",
        },
        {
            "text": "Mobile app redesign discussion. Rahul presented user research showing 68 percent of users abandon the onboarding flow at step 3. Team agreed to simplify onboarding to 2 steps maximum. Sarah volunteered to create new wireframes by March 1. Priya to coordinate with the development team on timeline.",
            "meeting_name": "Product Design Review",
            "date": "2026-02-25",
            "participants": "Rahul, Sarah, Priya",
            "decisions": "Simplify onboarding to 2 steps max",
            "owners": "Sarah (wireframes), Priya (dev coordination)",
            "status": "Wireframes in progress",
        },
        {
            "text": "Discussion about hiring a senior backend developer. Current team is overloaded with 3 major projects running simultaneously. Amit proposed opening a position immediately with a budget of 25-35 LPA. Decision: Open the position, Rahul to write the job description and post on LinkedIn by end of week.",
            "meeting_name": "Team Capacity Planning",
            "date": "2026-02-18",
            "participants": "Amit, Rahul, Priya",
            "decisions": "Open senior backend developer position at 25-35 LPA",
            "owners": "Rahul",
            "status": "Job posted, screening started",
        },
        {
            "text": "Client feedback review for Project Atlas. The client raised concerns about the delivery timeline slipping by 2 weeks. Root cause: API integration with their legacy system took longer than estimated. Sarah proposed adding a dedicated integration engineer. Decision: Allocate one engineer full-time to integration work for the next 2 sprints.",
            "meeting_name": "Project Atlas Standup",
            "date": "2026-02-27",
            "participants": "Sarah, Priya, Amit",
            "decisions": "Dedicate one engineer to integration for 2 sprints",
            "owners": "Sarah",
            "status": "Engineer assigned, integration ongoing",
        },
    ]

    if vector_store.collection.count() == 0:
        vector_store.add_meeting_chunks(seed_meetings)
        print(f"[VECTOR] Seeded {len(seed_meetings)} past meetings.")
    else:
        print(
            f"[VECTOR] Already has {vector_store.collection.count()} chunks, skipping seed."
        )


def load_past_meetings(vector_store: VectorStore, data_dir: str = "data/past_meetings"):
    """Load pre-written past meeting JSON files into ChromaDB."""
    import os

    if not os.path.exists(data_dir):
        print(f"[Vector Store] No data directory found at {data_dir}")
        return

    for filename in os.listdir(data_dir):
        if filename.endswith(".json"):
            filepath = os.path.join(data_dir, filename)
            with open(filepath, "r") as f:
                chunks = json.load(f)
            vector_store.add_meeting_chunks(chunks)
            print(f"[Vector Store] Loaded {filename} ({len(chunks)} chunks)")

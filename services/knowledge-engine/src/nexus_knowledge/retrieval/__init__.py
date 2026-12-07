"""Retrieval strategies behind one interface (RAG-006, ADR-0033).

Import from the submodules; this package module stays empty so `answering` can import `retrieval.base`
without pulling in the strategies (which import `answering`).
"""

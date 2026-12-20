# ADR-028 — Each checkout has its own writable Gradle home

Sandbox boundaries prevent Gradle processes from reliably negotiating cache locks, causing builds and pre-commit hooks to time out. Each checkout therefore has its own writable Gradle home and shares dependencies read-only. We accept the additional disk space and slower first build so separate checkouts can build concurrently.

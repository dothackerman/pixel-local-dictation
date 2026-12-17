---
name: research
description: Investigate a question against high-trust primary sources and return cited findings to the requesting conversation.
disable-model-invocation: true
---

<!-- Local edit: preserve conversation-only research output when syncing from upstream. -->

If you own the requesting conversation, delegate the investigation to a background agent with fresh context. Give it the question and relevant project context. If you are the delegated researcher, investigate directly.

Investigate against primary sources such as official documentation, source code, specs, and first-party APIs. Cite the source for each material claim and distinguish observations from inferences and open questions.

Return the findings to the conversation that requested them, whether it is grilling, ADR discussion, or issue work. Keep research output in that conversation. Never write a research report, scratch note, or research branch in the repository.

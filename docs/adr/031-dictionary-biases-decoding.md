# The Dictionary biases decoding, it does not rewrite text

A **Dictionary entry** raises the score of tokens that continue it while the recognizer decodes (**Boost**). Rewriting the recognized text afterwards was the alternative; we dropped it because a rewrite also fires on words the recognizer got right, while a Boost only tips a choice it was already weighing. The cost: biasing needs beam search, which is slower than greedy decoding, and too high a Boost inserts terms nobody said.

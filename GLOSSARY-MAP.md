# Glossary Map

## Contexts

- [App](./app/GLOSSARY.md): the dictation app on the phone, from the microphone key to the inserted text
- [Eval](./eval/GLOSSARY.md): the laptop tooling that measures the app against the owner's own speech

## Relationships

- **App → Eval**: Eval reads what the App collects (**Take records** and **Collected takes**) only after a pull to the laptop; the App never depends on Eval.
- **Shared language**: **Take**, **Stop wait**, **Candidate A**, **Adopted configuration** and **Listed term** are defined once, in App, and Eval uses them as defined there.

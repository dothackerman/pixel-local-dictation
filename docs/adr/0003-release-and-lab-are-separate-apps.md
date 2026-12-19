# Release and lab are separate apps

The lab build installs as its own app, `ch.og.dictation.lab`, beside the release, so Android keeps test data apart from owner data. We first used one app ID with separate folders per build, and dropped it because tests under that ID could still reach the owner's dictionary, History and recordings. A debug mode inside the release was rejected for the same reason. The cost: the app used daily is never exactly the app tested, and keyboard-handoff tests need the owner to switch voice input.

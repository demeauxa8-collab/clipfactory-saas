"""The editor V4: it searches, imagines, cuts on four tracks, watches itself and corrects.

One clip goes through the steps of a person who edits for a living:

    scout.py     reads the whole episode and notes the scenes worth a clip
    ideas.py     searches the web, imagines three edits per scene, keeps the best of the batch
    voice.py     the voice track first: what is said, in which order, where it breathes
    dress.py     then pictures, texts, sounds and music, on the timeline as it is heard
    timeline.py  turns words into milliseconds and crops; the renderer needs nothing else
    review.py    a stranger watches the clip; the editor corrects

Models name words, pictures and forms. Code owns every time, every crop and every rule that can be
measured. Nothing here chooses a moment, a sentence or a cut by hand.
"""

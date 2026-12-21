"""Reference mining for short-form clips: discover, rank and read top Shorts.

Offline research tooling. Nothing here is imported by the job runner. Network
access goes through small provider classes (search, metadata, video reader) so
tests run with fakes and production can swap yt-dlp for the YouTube Data API.
"""

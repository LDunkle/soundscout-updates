# SoundScout updates

Holds the number of the newest SoundScout beta build, which the app reads to tell testers when an update is ready.

Also holds `comebacks.json`: release dates artists have announced, gathered once a day by `comebacks/build.py` from English and Korean Wikipedia (text under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)) with Apple Music artist IDs from Wikidata (CC0). The app reads the file and shows a date only until Apple Music lists the release. `matches.json` is the job's memory of which artist is which.

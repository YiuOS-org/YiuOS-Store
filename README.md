# YiuOS-Store

The app list that Yiu Store reads on YiuOS phones, and the command that publishes it.
Yiu Store itself will be in [YiuOS-apps](https://github.com/YiuOS-org/YiuOS-apps).

| | |
| --- | --- |
| `catalog.json` | The apps, their texts and signing keys, and the Recommended apps |
| `yiustore/` | The command that checks apps, signs the list and publishes it |
| `docs/publishing.md` | **How to publish an app** |
| `gh-pages` branch | The published list. The command makes it; do not edit it |

The list uses F-Droid's format, so it also works in F-Droid. It has no accounts, no
counting and no tracking. The key that signs it is never stored here.

To run the tests: `python3 -m unittest discover -s tests -t .`

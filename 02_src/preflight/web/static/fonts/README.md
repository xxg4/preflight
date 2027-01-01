# The page's two fonts, served from the app itself

The design's typefaces, served by the web app rather than by Google Fonts (the user's decision, 2026-09-26): a
data-protection tool shouldn't make a founder's browser contact Google, and the page should look right offline. Both
are under the SIL Open Font License 1.1, whose text is beside each, and both are the projects' own unmodified web fonts,
downloaded on 2026-09-26 from the official repositories at the commits named below. Only the file names differ.

| File | Source | Bytes | SHA-256 |
|---|---|---|---|
| `PlusJakartaSans-Variable.woff2` | tokotype/PlusJakartaSans `fonts/webfonts/PlusJakartaSans[wght].woff2` | 60,612 | `49c62cf1fb70f225ea113361f0134a48858c3a7d0175173aa3e38a0c6c8539d2` |
| `PlusJakartaSans-Italic-Variable.woff2` | tokotype/PlusJakartaSans `fonts/webfonts/PlusJakartaSans-Italic[wght].woff2` | 65,896 | `c2b725042062d631489ce126ba1ebccf387453aacd8a46579631e8ec77004ec3` |
| `PlusJakartaSans-OFL.txt` | tokotype/PlusJakartaSans `OFL.txt` | 4,402 | `995c7199cab65954f545996326755daee7b63cc6b42b06c13da1f9502ab08a99` |
| `IBMPlexMono-Regular.woff2` | IBM/plex `packages/plex-mono/fonts/complete/woff2/IBMPlexMono-Regular.woff2` | 49,248 | `ba204497f16b6d334cee9d1e963a831b73e3a56e1d6300a8489d18df7214b350` |
| `IBMPlexMono-Medium.woff2` | IBM/plex `packages/plex-mono/fonts/complete/woff2/IBMPlexMono-Medium.woff2` | 50,400 | `33faf307fa6031fb4062276d7320a6d632de890cbb347576fd80cfa01077bc25` |
| `IBMPlexMono-SemiBold.woff2` | IBM/plex `packages/plex-mono/fonts/complete/woff2/IBMPlexMono-SemiBold.woff2` | 50,600 | `6a825b4824c01cbb401e829e5a066a1818411bcb3538b5a5792c5ca9b82343c3` |
| `IBMPlexMono-OFL.txt` | IBM/plex `packages/plex-mono/LICENSE.txt` | 4,456 | `7e6b2818edbd8f6a01ae80641cc8f16a51080d08fb4e532be3a0b6f74adb07da` |

- tokotype/PlusJakartaSans at `18d1cd2f7ea10481919d2f05c1f7064b7307fc26`: one variable font for the upright weights
  400 to 800 the design uses, and one for italic, which the law's text is set in.
- IBM/plex at `763c36ef9117782905ae010056dfbe8fd2653a25`: the three weights the design loaded, 400, 500 and 600. IBM
  reserves the font name "Plex", which binds modified versions only; these are unmodified.

`app.css` declares them with `@font-face`, and the page's content security policy allows fonts from the app alone.

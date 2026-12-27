# CS2 skin artwork

The three curated skin cards use original in-game inventory renders extracted from Counter-Strike 2, not generated artwork or photographs of real weapons. The files are bundled locally so the authenticated catalog loads reliably without third-party image requests at runtime. The catalog (`/v1/catalog` and `/inventory/catalog`) requires a signed-in Steam session and explicitly shows `owned: false` and `price: null`.

Source mirror: https://github.com/renzynx/cs2-assets/tree/19267528fe05df7dba6f4307ca16ec3a1f465c1e/static/panorama/images/econ/default_generated

| Local file | Original source filename |
| --- | --- |
| ak47-redline.png | weapon_ak47_cu_ak47_cobra_light_png.png |
| awp-asiimov.png | weapon_awp_cu_awp_asimov_light_png.png |
| m4a1s-printstream.png | weapon_m4a1_silencer_cu_m4a1s_printstream_light_png.png |

Game artwork belongs to Valve and the respective skin creators. The mirror is a third-party extraction, not an official Valve license grant. Confirm usage and redistribution rights before public distribution. No ownership, prices, wear condition or live Steam inventory are implied. The images are representative renders, not screenshots of a user's particular item.

Old fictional catalog favorites are not reassigned to unrelated real skins. Existing records remain available for account export; only current catalog IDs appear in the catalog favorites list.

## Mobile map banners
Dust II and Mirage are real HUD-free gameplay screenshots sourced from the community collection [GhostCap CS2 Map Images](https://github.com/ghostcap-gaming/cs2-map-images/tree/2b24f0bef2977698a168a1b52c8e2f50fcbf32e3/cs2). Local filenames: `banners/dust2.jpg` and `banners/mirage.webp`. Original Git blob hashes are preserved. The source invites use in CS2-related projects; this is community screenshot artwork, not an official Valve marketing banner or a separate Valve license grant. Review rights before public distribution. Both assets ship locally (approximately 1.12 MiB combined) The extensions match their actual image formats.

Additional Inferno, Ancient, Anubis, Nuke, Overpass, Train, Vertigo and Cache screenshots are from the same community collection and revision (`cs2/de_<map>.png`). They were resized and converted to WebP for mobile. Usage and redistribution rights must be reviewed before public distribution.

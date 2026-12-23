# Maintaining the layers

How to make the monthly release of the layers, what the inputs of the workflow Layers mean, and what to do when something fails.
What each workflow reads and writes is in the [README](../README.md#workflows-and-data-sources).

## Monthly release

All steps are manual runs: **Actions → (workflow) → Run workflow**, branch `main`. Inputs that are not named here keep their defaults.

### 1. Before the run

- No open [issue with the label `zdroje`](https://github.com/geokuk-community/geokuk-maps/issues?q=is%3Aissue+is%3Aopen+label%3Azdroje):
  the Sources check found every source available.
- No other draft `layers-YYYY-MM` waits in [Releases](https://github.com/geokuk-community/geokuk-maps/releases).
- The latest GeoKuk release has `GeoKuk-tema.zip` and `GeoKuk-tema-PAWS.zip`, each with its `.sha256`. Otherwise give the input
  `geokuk` the tag of a release (also a prerelease) that has them.
- About 3.5 hours in which up to 10 runners may be busy; other workflows of the organization wait for free ones.

### 2. Build the draft

Run **Layers** with:

| Input | Value |
|---|---|
| `regions` | `all` |
| `publish` | `draft` |
| `tag` | `layers-YYYY-MM`, for example `layers-2027-01`; always typed in |

The full run of [21 December 2026](https://github.com/geokuk-community/geokuk-maps/actions/runs/50925231521) took 3 h 18 min.
The run builds the regions, uploads them to a draft release and checks the draft (job `check-draft`). Users do not see a draft.

### 3. Check the draft

1. Every job `build` of the run is green. **A green `check-draft` alone is not enough:** the new files are merged into the catalogue
   of the previous release, so a region whose build failed keeps its old tourist layer, and the check passes.
2. No tourist layer points to an older release. This prints the ones that do, and nothing when all are new (it needs `gh` and write
   access to the repository, since a draft is not public):

   ```sh
   TAG=layers-2027-01
   gh release download "$TAG" --repo geokuk-community/geokuk-maps --pattern layers.json --output layers.json
   python3 -c 'import json, sys
   for layer in json.load(open("layers.json", encoding="utf-8"))["layers"]:
       if layer["type"] == "tourist" and not layer["files"][0]["url"].startswith(sys.argv[1] + "/"):
           print(layer["id"], layer["files"][0]["url"])' "$TAG"
   ```

   Contours and elevation of older releases are normal: they are built again only when their sources change (`dem_reuse`).
   So are the layers of the type `routes`, an older form of the tourist layer that is no longer built.
3. The warnings in the log of `check-draft`: a file close to 2 GiB, another draft, a theme rule that draws nothing.

### 4. Publish

Run **Layers** with `publish` = `finalize` and the same `tag`. It repeats the checks and publishes the draft as the latest release, in
about a minute. GeoKuk offers the new layers from then on.

**A published release cannot be changed.** A mistake found later needs a new release, see [below](#a-mistake-in-a-published-release).

### 5. After the release

1. <https://github.com/geokuk-community/geokuk-maps/releases/latest/download/layers.json> is the new catalogue.
2. Run **DEM manifest** (`tag` = `latest`) and have its pull request merged, if it opens one. Without it, contours and elevation built
   this month would be built again next month, and a repair of this release that does not build them would fail its check.
3. A few times a year refresh the test sample: **OSM test sample** with the run id of step 2 as `from_run`, within one day of that run.

Keep the older releases: the catalogue points to the contours and elevation in them.

## Inputs of Layers

| Input | Default | Meaning |
|---|---|---|
| `regions` | `europe/luxembourg` | Keys of the base maps separated by spaces or commas (`europe/luxembourg europe/germany/bayern`), or `all`. A region of `mapping/region-parts.json` builds contours and elevation in parts: `all` adds the parts, a single region needs them typed in (`europe/turkey europe/turkey:1/2 europe/turkey:2/2`) |
| `types` | `all` | `tourist`, `contours`, `dem` or all of them |
| `dem_reuse` | `changed` | `changed` keeps the contours and elevation of older releases while their sources are unchanged; `all` builds them again, for example after a change of the scripts |
| `parallel` | `2` | Concurrent processes for contours in one job |
| `writer` | `auto` | Memory use of the map writer for the tourist layer: `ram` is faster, `hd` needs less memory, `auto` takes `hd` for large regions |
| `publish` | `none` | What happens with the result, see the next table |
| `tag` | current month | Release tag `layers-YYYY-MM`, optionally with a suffix (`layers-2027-01b`). Always give it when `publish` is not `none` |
| `from_run` | – | Run id of an earlier Layers run whose files are published without building; with `publish` = `draft` or `release` |
| `osm_source` | `aws` | `aws` cuts the regions from the weekly planet, `geofabrik` downloads the extracts of Geofabrik, `sample` is for the pull request checks |
| `planet` | newest | Planet for `osm_source` = `aws`, `planet-YYMMDD` |
| `geokuk` | latest release | GeoKuk release whose themes the release carries; a prerelease only by its tag |

| `publish` | Builds | Writes to the draft | Publishes | Branch |
|---|---|---|---|---|
| `none` | yes | no, the files are only artifacts of the run (14 days) | no | any |
| `draft` | yes | yes, then checks it | no | any; use `main` |
| `check` | no | no, only checks it | no | any |
| `finalize` | no | no, only checks it | **yes** | `main` only |
| `release` | yes | yes, then checks it | **yes**, without a pause for step 3 | `main` only |

On another branch than `main` the job of `finalize` or `release` is skipped and nothing is published, without an error.

To try a change, run it with `publish` = `none` and one or two small regions.

## When something fails

A failed run publishes nothing. Open the failed job; the reason is usually in the last lines of its log.

### Repairing a draft

- **Some jobs failed** (a source was down, a runner was lost): on the page of the run choose **Re-run jobs → Re-run failed jobs**. It repeats
  the failed jobs and those that depend on them, so also `publish` and `check-draft`. The OSM extracts of a run are kept for one day.
- **The day has passed, or only some regions are wrong:** run Layers again with `publish` = `draft`, the same `tag`, only those `regions`,
  and the `planet` of the first run. The other regions of the draft stay.
- **Everything was built, only `publish` failed:** re-run the failed jobs. If that is not possible, run Layers with `publish` = `draft`, the same
  `tag` and `from_run` = the run id, within 14 days. The `tag` must be the one the files were built with, since their addresses contain it.
- **Only the themes are wrong:** run **Themes** with the `tag` of the draft and `geokuk`.
- After each repair repeat [step 3](#3-check-the-draft).

### Messages

| Where | Message | What to do |
|---|---|---|
| `plan` | `GeoKuk release … lacks …` or `The latest GeoKuk release … lacks …` | Give `geokuk` a release with both themes and their `.sha256` |
| `plan`, `check-draft` | `… has no valid build provenance attestation` | Do not publish. Take the themes of another GeoKuk release and report it in geokuk |
| `plan` | `No planet in the bucket`, `… is not in the bucket` | Check the name in `planet`; leave it empty for the newest one |
| `planet` | `MD5 of the planet stream … does not match …` | Re-run the failed jobs |
| `build` | `OSM_PBF … is missing` | The region was not cut: look for the failed job `planet` or `split` of the same run and re-run the failed jobs |
| `build` | Out of memory, or the limit of 6 hours | Tourist layer: run the region with `writer` = `hd`. Contours or elevation: build the region in parts (`mapping/region-parts.json`) |
| `publish` | `Release … is already published; refusing to change it in draft mode` | The tag is taken, use a suffix (`layers-2027-01b`) |
| `publish` | Warning `omitted: …` | A file has 2 GiB or more: build the region in parts (`mapping/region-parts.json`). `parts … only`: a part failed, re-run the failed jobs |
| `check-draft`, `finalize` | `… layer(s) of the previous release are missing` | Build the missing layers. If they were dropped on purpose, list them in `mapping/removed-layers.txt` |
| `check-draft`, `finalize` | `asset … missing`, `… bytes, catalog says …`, `catalog says sha256:…` | An upload is incomplete: re-run `publish`, or build the region again |
| `check-draft`, `finalize` | `… in the tag mapping, but in no header …` | The theme draws a tag that no map has. Rebuild the maps if the tag is new in `mapping/`, or take the themes of another GeoKuk release |
| `check-draft`, `finalize` | `layers.json does not match mapping/dem-manifest.json` | The manifest was not updated after the last release: run DEM manifest and merge its pull request. Otherwise contours or elevation of a region are gone from the catalogue: build them again |
| `finalize` | `Expected exactly one draft release layers-*, found …` | Give `tag`. `found 0` with a `tag`: there is no draft with it |
| `finalize` | `Published release … is not older than the draft …` | A newer release exists; build the draft again under a later tag |
| Run cancelled while waiting | – | Only one run per `tag` can wait, a further one cancels it. Start it again after the running one |

### A mistake in a published release

1. Fix the cause and merge it.
2. Run Layers with `publish` = `draft`, the affected `regions` and the next suffix as `tag` (`layers-2027-01b`). The other regions keep pointing to
   the published release. For a fault in contours or elevation add `dem_reuse` = `all`.
3. Check the draft as in step 3; the unaffected regions are listed there, which is right in this case. Then publish it.

Do not delete the faulty release: the new catalogue points to its other files.

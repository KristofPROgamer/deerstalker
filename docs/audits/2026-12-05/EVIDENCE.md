# Evidence and reproduction notes

The public edition contains the completed independent audit of cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb, its full findings matrix, the domain reports and selected synthetic receipts. Machine-local path prefixes are replaced by placeholders in published JSON. Measurement values are retained. The test summary is parsed from the two completed logs. Code links in the reports point to the audited revision. [Audit](AUDIT.md) · [Test summary](control/suite-results.json)

The included audit drivers record the procedures used in the original workspace. Several depend on the older audit harness, frozen synthetic fixtures, private runtime, or a separately installed local model. See the individual domain reports for prerequisites. Absolute workspace paths in historical reproduction examples describe that layout. Run the project's committed suite from the checkout with a qualified interpreter. See the [runtime guide](../../../WINDOWS_RUNTIME.md).

## Workspace-only inputs

These references identify original documents, logs, screenshots or supporting inputs kept in the audit workspace. SHA-256 values identify the original bytes. This edition omits raw operational/environment logs, browser profiles, runtime installations, weights and private settings.

<a id="r-765db4b3f74363"></a>
- `IMPLEMENTATION_PROMPT.md` — SHA-256 `189117d7692cc21e94384d0c8edc07437d3cf6d0b77772114a685ed4c7d7e84d`

<a id="r-b8429870b9a903"></a>
- `audit-work/independent-20261204/control/baseline-archive311.log` — SHA-256 `16835d90c5f68c423fe95f1f7494151978301a1c3e13a9364a937bbc2676ee80`

<a id="r-a22c066525763a"></a>
- `audit-work/independent-20261204/control/baseline-stock311.log` — SHA-256 `395d3fe7990ddaa24feb7aea38b4650ebdbbfa7e1b3ff8f5f6b8cf91db5dc7dc`

<a id="r-bc7dab2918bf70"></a>
- `audit-work/independent-20261204/control/before.json` — SHA-256 `e81e345597475fd852511dbb4b4e540e4bb964ec621c392d464a553745ad2b37`

<a id="r-44c3080f93e16d"></a>
- `audit-work/independent-20261204/control/install311.jsonl` — SHA-256 `99e4b8d5a52f0a006aad974c1d14d3882381bc81face67f274b8f391309e4c4b`

<a id="r-5868bf0b1e2f80"></a>
- `audit-work/independent-20261204/control/install311.log` — SHA-256 `241a8ac3846cf94a13680572cfac298ad336a7b6ab077625e4f5e8569fe36192`

<a id="r-966ead0a1c1287"></a>
- `audit-work/independent-20261204/control/install314.jsonl` — SHA-256 `375e1052a8a393110c3c7a19dd5097d988ae3466af65f5605206e2aea79275ac`

<a id="r-163e70103df866"></a>
- `audit-work/independent-20261204/control/install314.log` — SHA-256 `25b90f250d26a05eabc0df5084a5ad06addad0b1412163b152149e7f44e7fac2`

<a id="r-970166a615b61f"></a>
- `audit-work/independent-20261204/control/integrated311.log` — SHA-256 `c2c8afa8443b1da372913b202b3e391c0d629a558bf218e8a8c41bd24d60ea6f`

<a id="r-739f7d92ac2821"></a>
- `audit-work/independent-20261204/control/integrated314.log` — SHA-256 `9d484e3d88275fba29fc18a2dbbbb4fb634909a10d620edbccc0feab503bd076`

<a id="r-12e2665b90263b"></a>
- `audit-work/independent-20261204/control/test311.jsonl` — SHA-256 `4f023624380df8b061cf5f43fe5298ba638e349d0516068c3f61d66859e0820c`

<a id="r-63dc2eadf9fcb8"></a>
- `audit-work/independent-20261204/control/test314.jsonl` — SHA-256 `a8b35f36b8ad89a8478841b8a12d8e70f4c198c37f74680c6e9987f0b2958bb7`

<a id="r-3470e94d8561d2"></a>
- `audit-work/independent-20261204/quality/live-daemon-resumed.log` — SHA-256 `0a8db18dfe1029a1e64dffc29fd308df3183e15ec34dad92a6b0f3936e712379`

<a id="r-c48188b4b4f122"></a>
- `audit-work/independent-20261204/runtime/bench.json` — SHA-256 `aa35fc636a6104d1bf3cc97635a2d27362ca917ae630c86c90407cdce6a50392`

<a id="r-d78f177492ac54"></a>
- `audit-work/independent-20261204/runtime/browser/reopened-after-restart.png` — SHA-256 `72e7ede8cb632ed2e1b49e5e2854a54a6df692f6b7ef03eeadef7210d41069ea`

<a id="r-343432e6b58fb8"></a>
- `audit-work/independent-20261204/runtime/browser/report-unavailable.png` — SHA-256 `8b2e336d0b010c7f0c892cb1939e5918396b3a7f85c0ab41922f072a1a07adc0`

<a id="r-af7cdbbd49a323"></a>
- `audit-work/independent-20261204/runtime/picker.log` — SHA-256 `f09b704d0abdf05001091e3f4fbb72d6336299617d5870f0a1493bf231d800a9`

<a id="r-5adcda66b926cd"></a>
- `audit-work/independent-20261204/supply/gitleaks.log` — SHA-256 `88152ff336fec19fffedbf7cfcdff61d6f6b8c498134e1b0b6d3e80203920590`

<a id="r-26af31fd17842d"></a>
- `audit-work/independent-20261204/supply/provider-sandbox.json` — SHA-256 `3a5480e69d8fb050a2c28546cbfd2178b40d5b63eddd1473ce0c05a285efe186`

<a id="r-d40a6bf87aeefa"></a>
- `audit-work/independent-20261204/supply/public-artifacts-network-incomplete.json` — SHA-256 `2af0dd79e6041343244777bedd459a553f2515d0f046f44ec73d9c12933fa852`

<a id="r-18795fbd20d191"></a>
- `audit-work/remediation-20261203/qualification/release-final-medians.json` — SHA-256 `a6bf717be8a63e7249d378f463b61343bb3981534ff2e421a8fefd4fdc12dbda`

<a id="r-293682ec986734"></a>
- `audit-work/remediation-20261203/qualification/summarize_release.py` — SHA-256 `5675610d5f3be07bf5b7db429cdb96692e1dd3301d818356b4f18607c2fbfda8`

<a id="r-991593fd8f5da5"></a>
- `audit/04_ISSUE_REGISTER.json` — SHA-256 `4a4f679b6c22f079ff692d7fb8c0b050aa1d45530a342546f2cefee9e20ad771`

<a id="r-29be45b9efc6b8"></a>
- `audit/12_REMEDIATION_PLAN.md` — SHA-256 `a361b7c1269a697ca28266eb74c6214ab2d48c4c8359b7cc7605340dfdd6d626`

<a id="r-b2b2536ce88782"></a>
- `audit/13_REVISED_ROADMAP.md` — SHA-256 `c916f630f089279a5d07e4a82b3b6a7ac94e00548127763a61be4180eb7c6e55`

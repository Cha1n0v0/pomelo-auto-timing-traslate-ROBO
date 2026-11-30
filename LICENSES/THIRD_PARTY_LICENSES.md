# Third-party license audit manifest

This manifest records the licenses relevant to the POMELO v1.0.0 dependency
set. It is not a substitute for the complete license text shipped by each
dependency distribution.

| Component | License | Source / license reference |
| --- | --- | --- |
| PySide6 / Qt 6 | LGPL-3.0-or-later; Qt modules may have additional terms | https://doc.qt.io/qt-6/licensing.html |
| PyInstaller | GPL-2.0-or-later with bootloader exception | https://pyinstaller.org/en/stable/license.html |
| yt-dlp | Unlicense | https://github.com/yt-dlp/yt-dlp/blob/master/LICENSE |
| yt-dlp-ejs | MIT | https://github.com/yt-dlp/yt-dlp-ejs |
| openai-python | Apache-2.0 | https://github.com/openai/openai-python/blob/main/LICENSE |
| python-dotenv | BSD-3-Clause | https://github.com/theskumar/python-dotenv/blob/main/LICENSE |
| httpx / httpcore | BSD-3-Clause | https://github.com/encode/httpx/blob/master/LICENSE.md |
| websockets | BSD-3-Clause | https://github.com/python-websockets/websockets/blob/main/LICENSE |
| pydantic | MIT | https://github.com/pydantic/pydantic/blob/main/LICENSE |
| certifi | MPL-2.0 | https://github.com/certifi/python-certifi/blob/master/LICENSE |
| pycryptodome | BSD-like license | https://github.com/Legrandin/pycryptodome/blob/master/LICENSE.rst |

The portable build retains package-provided license files under its internal
package metadata where those files were present in the build output. Before
redistribution, review the exact dependency versions in
BUILD_DEPENDENCIES.txt and verify that any updated package adds no extra
notice requirement.

POMELO's own open-source license is intentionally not selected or added.

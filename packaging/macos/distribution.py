"""distribution.xml of the macOS installer: python3 distribution.py <version> <has arm64> <has x86_64>."""
import sys

version, has_arm, has_x86 = sys.argv[1], sys.argv[2] == "true", sys.argv[3] == "true"
MIN = {"arm64": "14.0", "x86_64": "14.0"}    # MACOSX_DEPLOYMENT_TARGET of the build (installer.yml)
refs, choices, lines = [], [], []
for arch, has in (("arm64", has_arm), ("x86_64", has_x86)):
    if not has:
        continue
    # without an Apple Silicon build the Intel build is installed on every Mac (Apple Silicon: through Rosetta 2)
    sel = "isArm()" if arch == "arm64" else ("!isArm()" if has_arm else "true")
    lines.append(f'    <line choice="app_{arch}"/>')
    choices.append(f'''  <choice id="app_{arch}" title="QSTEM" visible="false" selected="{sel}" enabled="false"
          description="QSTEM in the Applications folder, stem3 on the PATH and the working folder Documents/QSTEM.">
    <pkg-ref id="de.hu-berlin.physik.qstem.{arch}"/>
  </choice>''')
    refs.append(f'  <pkg-ref id="de.hu-berlin.physik.qstem.{arch}" version="{version}">qstem-app-{arch}.pkg</pkg-ref>')
archs = "arm64,x86_64" if has_x86 else "arm64"
print(f'''<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="2">
  <title>QSTEM {version}</title>
  <welcome file="welcome.html" mime-type="text/html"/>
  <license file="License.txt"/>
  <conclusion file="conclusion.html" mime-type="text/html"/>
  <background file="background.png" alignment="bottomleft" scaling="none"/>
  <options customize="allow" require-scripts="false" hostArchitectures="{archs}" rootVolumeOnly="true"/>
  <domains enable_localSystem="true"/>
  <installation-check script="check()"/>
  <script><![CDATA[
function isArm() {{ return system.sysctl('hw.optional.arm64') == 1; }}
function check() {{
  var arm = isArm(), v = system.version.ProductVersion;
  if (arm && !{str(has_arm or has_x86).lower()} || !arm && !{str(has_x86).lower()}) {{
    my.result.type = 'Fatal'; my.result.title = 'Not available';
    my.result.message = 'This QSTEM installer does not contain a version for this type of Mac.'; return false;
  }}
  var min = arm ? '{MIN["arm64"]}' : '{MIN["x86_64"]}';
  if (system.compareVersions(v, min) < 0) {{
    my.result.type = 'Fatal'; my.result.title = 'macOS ' + min + ' or newer';
    my.result.message = 'QSTEM needs macOS ' + min + ' or newer on this Mac.'; return false;
  }}
  return true;
}}
]]></script>
  <choices-outline>
{chr(10).join(lines)}
    <line choice="desktop"/>
  </choices-outline>
{chr(10).join(choices)}
  <choice id="desktop" title="Desktop icon" description="An alias of QSTEM on the desktop." start_selected="false">
    <pkg-ref id="de.hu-berlin.physik.qstem.desktop"/>
  </choice>
{chr(10).join(refs)}
  <pkg-ref id="de.hu-berlin.physik.qstem.desktop" version="{version}">qstem-desktop.pkg</pkg-ref>
</installer-gui-script>''')

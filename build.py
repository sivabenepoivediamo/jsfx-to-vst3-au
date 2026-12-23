#!/usr/bin/env python3
"""Builds one VST3 (plus an Audio Unit on macOS) per .jsfx file: the ysfx engine with that script embedded."""
import hashlib, os, pathlib, platform, re, shutil, string, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent
SRC, OUT = ROOT / "ysfx", ROOT / "dist"
COMMIT = "5c3452fee62583aa3d1b7e877d0c758c4024af89"

LOADER = '''static juce::File embeddedScriptFile()
{
    const juce::String text = juce::String::fromUTF8(BinaryData::script_jsfx, BinaryData::script_jsfxSize);
    // one folder per script version, so different builds never overwrite each other
    const juce::File file = juce::File::getSpecialLocation(juce::File::userApplicationDataDirectory)
        .getChildFile("JSFX-VST3").getChildFile("@NAME@").getChildFile(juce::String::toHexString(text.hashCode64()))
        .getChildFile("@NAME@.jsfx");
    if (!file.existsAsFile() || file.loadFileAsString() != text) {
        file.getParentDirectory().createDirectory();
        file.replaceWithText(text, false, false, "\\n");
    }
    return file;
}

'''

# Parameter panel: with auto-columns on (scripts without @gfx), up to 10 sliders stay in one column,
# up to 24 use two, more use three. Everything is visible without scrolling in the usual case.
PANEL_HEIGHT_OLD = """int YsfxParametersPanel::getRecommendedHeight(int heightAtLeast) const
{
    int height = 0;

    for (auto &comp : paramComponents)
        height += comp->getHeight();

    return juce::jmax(height, heightAtLeast);
}"""
PANEL_HEIGHT_NEW = """void YsfxParametersPanel::setAutoColumns(bool enable)
{
    if (m_autoColumns != enable) {
        m_autoColumns = enable;
        resized();
    }
}

int YsfxParametersPanel::getColumns() const
{
    const int n = paramComponents.size();
    if (!m_autoColumns || n <= 10) return 1;
    return n <= 24 ? 2 : 3;
}

int YsfxParametersPanel::getRecommendedHeight(int heightAtLeast) const
{
    const int n = paramComponents.size();
    const int columns = getColumns();
    const int rows = (n + columns - 1) / columns;
    int height = 0;

    for (int c = 0; c < columns; ++c) {
        int columnHeight = 0;
        for (int i = c * rows; i < juce::jmin(n, (c + 1) * rows); ++i)
            columnHeight += paramComponents[i]->getHeight();
        height = juce::jmax(height, columnHeight);
    }

    return juce::jmax(height, heightAtLeast);
}"""
PANEL_RESIZED_OLD = """void YsfxParametersPanel::resized()
{
    auto area = getLocalBounds();

    for (auto *comp : paramComponents)
        comp->setBounds(area.removeFromTop(comp->getHeight()));
}"""
PANEL_RESIZED_NEW = """void YsfxParametersPanel::resized()
{
    const int n = paramComponents.size();
    const int columns = getColumns();
    const int rows = (n + columns - 1) / columns;
    const int columnWidth = getWidth() / columns;

    for (int c = 0; c < columns; ++c) {
        juce::Rectangle<int> area(c * columnWidth, 0, columnWidth, getHeight());
        for (int i = c * rows; i < juce::jmin(n, (c + 1) * rows); ++i)
            paramComponents[i]->setBounds(area.removeFromTop(paramComponents[i]->getHeight()));
    }
}"""

def run(*cmd, cwd=None):
    subprocess.run([str(c) for c in cmd], cwd=cwd, check=True)

def sub(path, old, new):
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise RuntimeError(f"patch failed in {path.name}: {old!r}")
    path.write_text(text.replace(old, new), encoding="utf-8")

def clean(text):   # safe to paste into CMake and C++ strings
    return re.sub(r"[^A-Za-z0-9 _.-]", "", text).strip(" .")

def find_scripts():
    skip = {"ysfx", "dist", ".git", ".github"}
    return sorted(p for p in ROOT.rglob("*")
                  if p.is_file() and p.suffix.lower() == ".jsfx"
                  and not skip & set(p.relative_to(ROOT).parts[:-1]))

def describe(script):
    text = script.read_text(encoding="utf-8", errors="replace")
    if re.search(r"^(import\s|filename:)", text, re.M):
        raise ValueError("uses import/filename: lines; only single-file scripts can be embedded")
    name = clean(script.stem)
    if not name:
        raise ValueError("the file name needs some letters or digits")
    found = re.search(r"^author:(.*)$", text, re.M)
    author = (found and clean(found.group(1))) or "JSFX"
    # 4-character plugin ID derived from the name, so it stays the same between builds
    number = int(hashlib.sha1(name.encode()).hexdigest(), 16)
    chars = string.ascii_letters + string.digits
    code = "J" + "".join(chars[(number // 62 ** i) % 62] for i in range(3))
    # audio inputs (or an @sample section with no pins declared) make it an effect, otherwise an instrument
    pins = re.findall(r"^in_pin:\s*(.*?)\s*$", text, re.M)
    is_fx = pins != ["none"] if pins else bool(re.search(r"^@sample", text, re.M))
    # an AU effect only receives MIDI if it is declared as a "music effect"
    if not is_fx:
        au_type = "kAudioUnitType_MusicDevice"
    elif re.search(r"\bmidirecv", text):
        au_type = "kAudioUnitType_MusicEffect"
    else:
        au_type = "kAudioUnitType_Effect"
    return name, author, code, is_fx, au_type

def fetch_engine():
    if (SRC / "CMakeLists.txt").exists():
        return
    run("git", "init", "-q", SRC)
    run("git", "fetch", "-q", "--depth", "1", "https://github.com/JoepVanlier/ysfx.git", COMMIT, cwd=SRC)
    run("git", "checkout", "-q", "FETCH_HEAD", cwd=SRC)
    run("git", "submodule", "update", "-q", "--init", "--recursive", "--depth", "1", cwd=SRC)

def patch(name, author, code, is_fx, au_type):
    run("git", "checkout", "-q", "--", ".", cwd=SRC)   # undo the previous script's patch

    # ---- plugin identity, VST3 and AU only, embed the script ----
    f = SRC / "cmake.plugin.txt"
    t = f.read_text(encoding="utf-8")
    a, b = t.index("    clap_juce_extensions_plugin("), t.index("endfunction()")
    f.write_text(t[:a] + t[b:], encoding="utf-8")
    unused = "ysfx_plugin_instrument TRUE" if is_fx else "ysfx_plugin FALSE"
    sub(f, f"add_new_target({unused})", "")
    sub(f, 'PLUGIN_CODE "ysf${CODE_END}"', f'PLUGIN_CODE "{code}"')
    sub(f, 'PLUGIN_MANUFACTURER_CODE "S4IK"', 'PLUGIN_MANUFACTURER_CODE "DFum"')
    sub(f, 'PRODUCT_NAME "ysfx-s${SUFFIX}"', f'PRODUCT_NAME "{name}"')
    sub(f, 'JUCE_PLUGIN_NAME "ysfx-s${SUFFIX}"', f'JUCE_PLUGIN_NAME "{name}"')
    sub(f, 'JUCE_DESCRIPTION "Host for JSFX plugins"', f'JUCE_DESCRIPTION "{name} (JSFX)"')
    sub(f, 'COMPANY_NAME "Jean Pierre Cimalando / Joep Vanlier"', f'COMPANY_NAME "{author}"')
    sub(f, 'BUNDLE_ID "Jean_Pierre_Cimalando__Joep_Vanlier"', f'BUNDLE_ID "com.jsfx.{code}"')
    # JUCE ignores the AU format on Windows and Linux
    sub(f, 'AU_MAIN_TYPE "kAudioUnitType_Effect"', f'AU_MAIN_TYPE "{au_type}"')
    sub(f, 'VST3_CATEGORIES "${CATEGORY}"',
        'VST3_CATEGORIES "Fx"' if is_fx else 'VST3_CATEGORIES "Instrument" "Tools"')
    marker = "    target_compile_definitions(\"${target_name}\"\n    PUBLIC"
    sub(f, marker,
        "    juce_add_binary_data(EmbeddedScript SOURCES \"${PROJECT_SOURCE_DIR}/script.jsfx\")\n"
        "    target_link_libraries(\"${target_name}\" PRIVATE EmbeddedScript)\n\n" + marker)

    # ---- load the embedded script on startup and on project recall ----
    f = SRC / "plugin" / "processor.cpp"
    sub(f, "YsfxProcessor::YsfxProcessor()\n",
        LOADER.replace("@NAME@", name) + "YsfxProcessor::YsfxProcessor()\n")
    sub(f, "    addListener(m_impl.get());\n}",
           "    addListener(m_impl.get());\n\n    loadJsfxFile(embeddedScriptFile().getFullPathName(), nullptr, false, false);\n}")
    sub(f, 'path = root.getProperty("path").toString();', "path = embeddedScriptFile();")
    sub(f, '#include "processor.h"', '#include "processor.h"\n#include <BinaryData.h>')

    # ---- hide the JSFX host toolbar so only the script's GUI shows ----
    sub(SRC / "plugin" / "editor.h", "int m_headerSize{45};", "int m_headerSize{0};")

    # ---- scripts without @gfx: lay the sliders out in columns so none fall off the window ----
    f = SRC / "plugin" / "components" / "parameters_panel.h"
    sub(f, "    int getRecommendedHeight(int heightAtLeast = 125) const;",
           "    int getRecommendedHeight(int heightAtLeast = 125) const;\n"
           "    void setAutoColumns(bool enable);\n"
           "    int getColumns() const;")
    sub(f, "    juce::OwnedArray<YsfxParameterDisplayComponent> paramComponents;",
           "    juce::OwnedArray<YsfxParameterDisplayComponent> paramComponents;\n"
           "    bool m_autoColumns{false};")
    f = SRC / "plugin" / "components" / "parameters_panel.cpp"
    sub(f, PANEL_HEIGHT_OLD, PANEL_HEIGHT_NEW)
    sub(f, PANEL_RESIZED_OLD, PANEL_RESIZED_NEW)

    f = SRC / "plugin" / "editor.cpp"
    sub(f, "    int parameterHeight = m_miniParametersPanel->getRecommendedHeight(0);\n",
           "    const bool hasGfxSection = fx && ysfx_has_section(fx, ysfx_section_gfx);\n"
           "    m_miniParametersPanel->setAutoColumns(!hasGfxSection);\n"
           "    m_parametersPanel->setAutoColumns(!hasGfxSection);\n"
           "    int parameterHeight = m_miniParametersPanel->getRecommendedHeight(0);\n")
    sub(f, "int w = juce::jmax(defaultEditorWidth, (int)(gfxDim[0] * scaling_factor) + 2 * sideTrim);",
           "int w = gfxDim[0] ? (int)gfxDim[0]\n"
           "                 : hasGfxSection ? 700 : juce::jmax(600, m_miniParametersPanel->getColumns() * 460);")
    sub(f, "int h = juce::jmax(defaultEditorHeight, (int)(gfxDim[1] * scaling_factor) + m_self->m_headerSize + 2 * bottomTrim);",
           "int h = gfxDim[1] ? (int)gfxDim[1]\n"
           "                 : hasGfxSection ? 500 : (parameterHeight > 0 ? 0 : defaultEditorHeight);\n"
           "        if (w > 1200) { h = h * 1200 / w; w = 1200; }\n"
           "        juce::ignoreUnused(scaling_factor);")
    sub(f, "m_self->setSize(w, h + parameterHeight);",
           "m_self->setSize(w, hasGfxSection ? h + parameterHeight : juce::jmin(h + parameterHeight, 900));")
    # the slider view was sized from the full parameter list even when showing the visible-only one
    sub(f, "viewed->setSize(centerArea.getWidth(), m_parametersPanel->getRecommendedHeight(centerArea.getHeight()));",
           "viewed->setSize(centerArea.getWidth(), static_cast<YsfxParametersPanel *>(viewed)->getRecommendedHeight(centerArea.getHeight()));")

def build(script):
    name, author, code, is_fx, au_type = describe(script)
    patch(name, author, code, is_fx, au_type)
    shutil.copyfile(script, SRC / "script.jsfx")
    config = ["-DCMAKE_BUILD_TYPE=Release", "-DYSFX_PLUGIN_COPY=OFF", "-DYSFX_STATIC_CRT=ON"]
    if platform.system() == "Darwin":
        config += ["-DCMAKE_OSX_ARCHITECTURES=x86_64;arm64", "-DCMAKE_OSX_DEPLOYMENT_TARGET=10.13"]
    run("cmake", "-S", SRC, "-B", SRC / "build", *config)
    target = "ysfx_plugin" if is_fx else "ysfx_plugin_instrument"
    formats = [("VST3", "vst3")]
    if platform.system() == "Darwin":
        formats.append(("AU", "component"))
    # one format at a time, so a failing AU build still leaves you the VST3
    for fmt, extension in formats:
        run("cmake", "--build", SRC / "build", "--config", "Release", "--target", f"{target}_{fmt}",
            "--parallel", os.cpu_count() or 2)
        bundles = [p for p in (SRC / "build").rglob(f"{name}.{extension}") if p.is_dir()]
        if not bundles:
            raise RuntimeError(f"build finished but {name}.{extension} was not found")
        shutil.copytree(bundles[0], OUT / f"{name}.{extension}", symlinks=True)

def main():
    scripts = find_scripts()
    if not scripts:
        sys.exit("No .jsfx files found")
    names = [clean(s.stem).lower() for s in scripts]
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()
    fetch_engine()
    failed = []
    for script, key in zip(scripts, names):
        print(f"\n=== {script.relative_to(ROOT)} ===", flush=True)
        try:
            if names.count(key) > 1:
                raise ValueError("another script has the same file name")
            build(script)
        except Exception as error:   # carry on with the remaining scripts
            failed.append(f"{script.relative_to(ROOT)}: {error}")
    shutil.copy(SRC / "LICENSE", OUT / "LICENSE-ysfx.txt")
    print(f"\nBuilt {len(scripts) - len(failed)} of {len(scripts)} into {OUT}")
    if failed:
        sys.exit("Failed:\n  " + "\n  ".join(failed))

if __name__ == "__main__":
    main()

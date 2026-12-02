"""Build a local reference gallery from selected, CC-BY open-access articles."""

from __future__ import annotations

import argparse
import concurrent.futures
import html
import io
import json
import re
import time
import urllib.error
import urllib.request
from datetime import date
from hashlib import sha256
from pathlib import Path
from string import Template
from subprocess import run
from tempfile import TemporaryDirectory
from urllib.parse import quote, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
IMAGE_PATH = Path("assets/images")
DATA_DIR = ROOT / "data"
DOCS_DIR = ROOT / "docs"
MANIFEST = DATA_DIR / "sources.json"
CURATED = DATA_DIR / "curated-figures.json"
RESOURCES = DATA_DIR / "resources.json"
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
FOCUS_TOPIC = "类脑计算与模型"
USER_AGENT = "ResearchFigureReferenceGallery/1.0 (educational local collection)"
SELECTED = {
    FOCUS_TOPIC: [
        "PMC10803782", "PMC8455577", "PMC7426273", "PMC7367848",
        "PMC10917819", "PMC9068614", "PMC7814066", "PMC8791835",
    ],
    "神经形态硬件": [],
    "果蝇与感觉": [
        "PMC11446842", "PMC11446831", "PMC11446845", "PMC11525180",
        "PMC11446846", "PMC12119369", "PMC11621569", "PMC8105414",
        "PMC7893153", "PMC11228034", "PMC12048489", "PMC12559195",
    ],
    "神经环路与决策": [
        "PMC11499283", "PMC11903320", "PMC12408363", "PMC12408349",
        "PMC10172131", "PMC10665198", "PMC9892006", "PMC9360402",
        "PMC7229188", "PMC6662698", "PMC10015009", "PMC8408193",
    ],
    "网络与复杂系统": [
        "PMC9649740", "PMC8342694", "PMC7930026", "PMC6465316",
        "PMC6707263", "PMC10761873", "PMC8149673", "PMC11161514",
    ],
    "群体行为与动力学": [
        "PMC8590009", "PMC7264142", "PMC8748659", "PMC9090766",
    ],
    "脑图谱与成像": [
        "PMC9021021", "PMC10060165", "PMC8497570", "PMC6814749",
        "PMC9381504", "PMC7801665", "PMC9395399", "PMC9038754",
    ],
}

TYPE_PATTERNS = {
    "示意图 / 方法": (
        r"\b(?:schematics?|illustrat(?:ions?|ed)|(?:block |circuit )?diagrams?|workflows?|pipelines?|framework|"
        r"experimental (?:design|set[ -]?up|paradigm|protocol)|(?:protocol|procedure) for training|"
        r"(?:chip|circuit|hardware|system|model|network|GNN|neuromorphic) architectures?|"
        r"conceptual (?:model|circuit|framework|diagram)|qualitative sketch|"
        r"(?:memristor|crossbar) (?:array|circuit) (?:layout|design)|"
        r"overview of (?:the )?(?:experiment|method|model|architecture|system|workflow)\w*)\b"
    ),
    "网络 / 连接组": (
        r"\b(?:network|(?:structural|functional|synthetic) networks|connectomes?|connectivity|graph|"
        r"(?:directed|weighted|bipartite) graphs|connectomic|neuron(?:al)? circuits?|"
        r"synaptic wiring|wiring diagrams?|circuit (?:topology|connectivity)|neuropil[-–]neuropil projections?)\b"
    ),
    "曲线 / 时间序列": (
        r"\b(?:time[ -](?:courses?|series)|traces?|trajector(?:y|ies)|dynamics|temporal|over time|"
        r"as a function of time|line plots?|(?:response|learning|psychometric|neurometric|tuning) curves?|"
        r"(?:solid|dashed|dotted) curves? represent|spike trains?|raster plots?|(?:spike|event) rasters?|"
        r"firing rates?|spike rate (?:traces?|time[ -]courses?|over time)|"
        r"membrane potentials?|voltage time[ -]courses?|waveforms?|phase portraits?|(?:strange |chaotic )?attractors?|"
        r"bifurcation (?:diagrams?|plots?|curves?)|peri[- ]?stimulus time histograms?|PSTHs?)\b"
    ),
    "热图 / 矩阵": (
        r"\b(?:heat[ -]?maps?|(?<!extracellular )(?:matrix|matrices)|"
        r"correlation maps?|spectrograms?|time[ -]frequency (?:maps?|plots?)|"
        r"(?:firing |spike )?rate maps|colou?red tiles represent)\b"
    ),
    "散点 / 降维": (
        r"\b(?:scatter[ -]?plots?|embeddings?|principal components?|PCA|UMAPs?|t[-‐‑– ]SNE|"
        r"dimensionality reduction|(?:neural|low[ -]dimensional|latent) manifolds?|manifold (?:learning|embeddings?)|"
        r"(?:state|latent|phase)[ -]space (?:plots?|projections?|trajectories)|latent[ -]spaces?)\b"
    ),
    "显微 / 脑成像": (
        r"\b(?:microscop\w*|micrographs?|imaging|fluorescen\w*|[fd]?MRI|confocal|brain images|stain\w*|"
        r"(?:two|2)[-‐‑ ]photon(?:s| microscopy| imaging)?|calcium (?:imaging|fluorescence)|"
        r"electron (?:microscopy|micrographs?)|histolog(?:y|ical sections?)|immunofluorescen\w*|epifluorescen\w*|"
        r"anatomical (?:images?|maps?|sections?|reconstructions?)|tractography (?:atlas|atlases|maps?)|"
        r"(?:sagittal|coronal|brain) slices|Swanson (?:flat )?maps)\b"
    ),
    "统计 / 分布": (
        r"\b(?:box[ -]?plots?|box[- ]and[- ]whisker(?:s| plots?)?|violin plots?|bar (?:plots?|charts?|graphs?)|"
        r"(?:error bars?|bars (?:show|represent|indicate) the mean)|histograms?|distributions?|statistical|quantification|"
        r"interquartile range|cumulative distribution functions?|(?:probability|prob\.)\s*density(?: functions?)?|"
        r"kernel density (?:estimates?|plots?)|receiver operating characteristic|(?-i:ROC)|"
        r"(?:mean|average) (?:test|classification) accuracy|"
        r"(?:accuracy|effect[ -]size) comparisons?|comparison of (?:test |classification )?accurac(?:y|ies)|"
        r"comparison of effect sizes)\b"
    ),
}

# Exclude figures with indications of third-party artwork or a separate reuse credit.
EXTERNAL_CREDIT = re.compile(
    r"adapted from|modified from|reproduced from|reprinted from|"
    r"permission of|with permission|biorender|image credit|"
    r"copyright|creative commons|©|licensed under",
    re.IGNORECASE,
)
XLINK = "{http://www.w3.org/1999/xlink}href"


def figure_tags(caption, figure_title=""):
    text = f"{caption}\n{figure_title}"
    return [tag for tag, pattern in TYPE_PATTERNS.items() if re.search(pattern, text, re.I)]


def get(url: str, attempts: int = 3) -> bytes:
    error = None
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=35) as response:
                return response.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            error = exc
            time.sleep(0.7 * (attempt + 1))
    raise RuntimeError(f"{url}: {error}")


def words(node) -> str:
    if node is None:
        return ""
    return " ".join("".join(node.itertext()).split())


def article(category: str, pmcid: str):
    from lxml import etree

    url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    root = etree.fromstring(get(url), parser)
    meta = root.find("./front/article-meta")
    if meta is None:
        raise ValueError(f"{pmcid}: missing article metadata")

    license_links = meta.xpath("./permissions/license//ext-link/@xlink:href", namespaces={"xlink": "http://www.w3.org/1999/xlink"})
    license_url = next((link for link in license_links if re.search(r"creativecommons\.org/licenses/by/4\.0/?", link)), None)
    if not license_url:
        raise ValueError(f"{pmcid}: no explicit CC BY 4.0 article license")
    license_url = CC_BY

    title = words(meta.find("./title-group/article-title"))
    journal = words(root.find("./front/journal-meta/journal-title-group/journal-title"))
    doi = words(meta.find("./article-id[@pub-id-type='doi']"))
    year = next((words(y) for y in meta.xpath("./pub-date/year") if words(y)), "")
    first_author = meta.find("./contrib-group/contrib[@contrib-type='author']/name")
    surname = words(first_author.find("surname")) if first_author is not None else ""
    author = (surname + " et al.") if surname else "See paper"
    if not (title and doi and year):
        raise ValueError(f"{pmcid}: incomplete citation")

    results = []
    media_urls = None
    for fig in root.xpath("./body//fig[not(ancestor::fig)]"):
        fig_id = fig.get("id", "")
        label = words(fig.find("label"))
        caption = fig.find("caption")
        caption_text = words(caption)
        if not fig_id or not label or not caption_text or fig.find("permissions") is not None:
            continue
        if EXTERNAL_CREDIT.search(caption_text):
            continue
        graphic = None
        for candidate in fig.xpath(".//graphic[not(ancestor::caption)]"):
            href = candidate.get(XLINK, "")
            pi = candidate.xpath("processing-instruction('cloudpmc-path')")
            if not re.search(r"\.(jpe?g|png|webp|tiff?)$", href, re.I):
                continue
            if not pi:
                urn = candidate.xpath("processing-instruction('image-cloudpmc-urn')")
                if urn and urn[0].text.strip().startswith("urn:cdn:blobs/"):
                    graphic = "https://cdn.ncbi.nlm.nih.gov/pmc/" + quote(urn[0].text.strip()[len("urn:cdn:"):], safe="/")
                    break
            if pi:
                path = pi[0].text.strip()
                if path.startswith("blobs/"):
                    graphic = "https://cdn.ncbi.nlm.nih.gov/pmc/" + quote(path, safe="/")
                    break
            if media_urls is None:
                page = get(f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/").decode("utf-8", errors="replace")
                found_urls = re.findall(r"https://cdn\.ncbi\.nlm\.nih\.gov/pmc/blobs/[^\s\"'<>]+", page)
                media_urls = {unquote(Path(urlsplit(html.unescape(url)).path).name): html.unescape(url) for url in found_urls}
            if href in media_urls:
                graphic = media_urls[href]
                break
        if graphic is None:
            continue
        figure_title = words(caption.find("title")) or caption_text[:180]
        tags = figure_tags(caption_text, figure_title)
        filename = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{pmcid}-{fig_id}") + ".webp"
        results.append({
            "id": f"{pmcid}-{fig_id}", "category": category, "paper": title,
            "journal": journal, "year": year, "author": author, "doi": doi,
            "pmcid": pmcid, "label": label, "figure_title": figure_title,
            "caption": caption_text, "tags": tags, "image": (IMAGE_PATH / filename).as_posix(),
            "original": graphic,
            "paper_url": f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/#{quote(fig_id)}",
            "doi_url": f"https://doi.org/{doi}", "license": license_url,
        })
    return results


def image_content(figure):
    url = figure["original"]
    if figure.get("figure_view") == "aip":
        from lxml import html as html_parser

        if urlsplit(url).hostname != "pubs.aip.org":
            raise ValueError(f"Unexpected AIP figure page: {url}")
        page = html_parser.fromstring(get(url))
        image_url, = page.xpath('//img[contains(concat(" ", normalize-space(@class), " "), " content-image ")]/@src')
        image = urlsplit(image_url)
        if image.scheme != "https" or image.hostname != "aipp.silverchair-cdn.com":
            raise ValueError(f"Unexpected AIP image host for {url}")
        return get(image_url)
    if not (crop := figure.get("pdf_crop")):
        return get(url)

    page = str(crop["page"])
    # Crop coordinates are in PDF points, measured from the top left.
    left, top, right, bottom = (round(point * 3) for point in crop["box"])
    with TemporaryDirectory() as directory:
        pdf = Path(directory) / "article.pdf"
        pdf.write_bytes(get(url.split("#", 1)[0]))
        return run([
            "pdftoppm", "-f", page, "-l", page, "-r", "216", "-png", "-singlefile",
            "-x", str(left), "-y", str(top), "-W", str(right - left), "-H", str(bottom - top),
            str(pdf),
        ], capture_output=True, check=True, timeout=30).stdout


def save_image(figure):
    from PIL import Image, ImageOps

    target = ROOT / figure["image"]
    if target.exists():
        try:
            with Image.open(target) as previous:
                previous.verify()
            return figure
        except OSError:
            pass
    content = image_content(figure)
    with Image.open(io.BytesIO(content)) as source:
        source.load()
        image = ImageOps.exif_transpose(source)
        if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
            rgba = image.convert("RGBA")
            background = Image.new("RGBA", rgba.size, "white")
            image = Image.alpha_composite(background, rgba).convert("RGB")
        else:
            image = image.convert("RGB")
        image.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
        with TemporaryDirectory(dir=target.parent) as directory:
            pending = Path(directory) / target.name
            image.save(pending, "WEBP", quality=90, method=4)
            pending.replace(target)
    return figure


def read_json(path, expected_type):
    def reject_constant(token):
        raise ValueError(f"{token} is not valid JSON")

    try:
        data = json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc
    if not isinstance(data, expected_type):
        raise ValueError(f"{path.name}: expected a JSON {expected_type.__name__}")
    return data


def nonempty_string(value):
    return isinstance(value, str) and bool(value.strip())


def require_https(url, location):
    if isinstance(url, str) and url.startswith("https://") and not re.search(r"\s", url):
        try:
            if urlsplit(url).hostname:
                return
        except ValueError:
            pass
    raise ValueError(f"{location}: expected an HTTPS URL, got {url!r}")


def validate_figure(figure, location):
    if not isinstance(figure, dict):
        raise ValueError(f"{location}: expected a figure object")
    location = f"{location} ({figure.get('id')!r})"
    for field in ("id", "paper", "label", "caption", "doi"):
        if not nonempty_string(figure.get(field)):
            raise ValueError(f"{location}: {field} must be a non-empty string")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", figure["id"]):
        raise ValueError(f"{location}: invalid figure ID")
    category = figure.get("category")
    if not isinstance(category, str) or category not in SELECTED:
        raise ValueError(f"{location}: unknown category {category!r}")
    if figure.get("license") != CC_BY:
        raise ValueError(f"{location}: license must be {CC_BY}")
    tags = figure.get("tags")
    if not isinstance(tags, list):
        raise ValueError(f"{location}: tags must be a list")
    seen = set()
    for tag in tags:
        if not isinstance(tag, str) or tag not in TYPE_PATTERNS:
            raise ValueError(f"{location}: invalid tag {tag!r}")
        if tag in seen:
            raise ValueError(f"{location}: duplicate tag {tag!r}")
        seen.add(tag)
    for field in ("original", "paper_url", "doi_url"):
        require_https(figure.get(field), f"{location}.{field}")
    if "license_evidence" in figure:
        require_https(figure["license_evidence"], f"{location}.license_evidence")


def curated_figures(*, required=False):
    if not required and not CURATED.exists():
        return []
    figures = []
    seen = set()
    for index, paper in enumerate(read_json(CURATED, list)):
        if not isinstance(paper, dict) or not nonempty_string(paper.get("source_id")):
            raise ValueError(f"{CURATED.name}[{index}]: expected a paper with a non-empty source_id")
        source_id = paper["source_id"]
        items = paper.get("figures")
        if not isinstance(items, list):
            raise ValueError(f"{CURATED.name} ({source_id}): figures must be a list")
        metadata = {key: value for key, value in paper.items() if key not in ("source_id", "figures")}
        category = metadata.get("category")
        if not isinstance(category, str) or category not in SELECTED or metadata.get("license") != CC_BY:
            raise ValueError(f"{CURATED.name} ({source_id}): invalid topic or license")
        for index, item in enumerate(items):
            if not isinstance(item, dict) or not nonempty_string(item.get("id")):
                raise ValueError(f"{CURATED.name} ({source_id}).figures[{index}]: expected a non-empty id")
            figure_id = f"{source_id}-{item['id']}"
            if figure_id in seen:
                raise ValueError(f"{CURATED.name}: duplicate figure ID {figure_id}")
            figure = {
                **metadata, **item,
                "id": figure_id,
                "curated": True,
                "image": (IMAGE_PATH / f"{figure_id}.webp").as_posix(),
            }
            figure.setdefault("doi_url", f"https://doi.org/{figure.get('doi', '')}")
            validate_figure(figure, CURATED.name)
            seen.add(figure_id)
            figures.append(figure)
    return figures


def validate_resource_urls(value, location):
    if isinstance(value, list):
        for index, item in enumerate(value):
            validate_resource_urls(item, f"{location}[{index}]")
    elif isinstance(value, dict):
        for key, item in value.items():
            if key == "url":
                require_https(item, f"{location}.url")
            else:
                validate_resource_urls(item, f"{location}.{key}")
    elif isinstance(value, str):
        for url in re.findall(r"""\b[a-zA-Z][a-zA-Z\d+.-]*://[^\s<>"']+""", value):
            require_https(url, location)


def check_manifests():
    data = read_json(MANIFEST, dict)
    curated = curated_figures(required=True)
    resources = read_json(RESOURCES, list)
    validate_resource_urls(resources, RESOURCES.name)

    figures = data.get("figures")
    if not isinstance(figures, list):
        raise ValueError(f"{MANIFEST.name}: figures must be a list")
    by_id = {}
    by_citation = {}
    previews = set()
    for index, figure in enumerate(figures):
        validate_figure(figure, f"{MANIFEST.name}.figures[{index}]")
        figure_id = figure["id"]
        if figure_id in by_id:
            raise ValueError(f"{MANIFEST.name}: duplicate figure ID {figure_id}")
        citation = (figure["doi"].lower(), figure["label"].lower())
        if citation in by_citation:
            raise ValueError(
                f"{MANIFEST.name}: duplicate DOI and label {citation!r} "
                f"for {by_citation[citation]} and {figure_id}"
            )
        by_id[figure_id] = figure
        by_citation[citation] = figure_id

        image = figure.get("image")
        if not nonempty_string(image):
            raise ValueError(f"{MANIFEST.name} ({figure_id}): image must be a non-empty path")
        path = ROOT / image
        if "\0" in image:
            raise ValueError(f"{MANIFEST.name} ({figure_id}): invalid preview path {image!r}")
        if not path.is_file():
            raise ValueError(f"{MANIFEST.name} ({figure_id}): missing preview {image}")
        if webp_preview_size(path) is None:
            raise ValueError(f"{MANIFEST.name} ({figure_id}): invalid WebP dimensions in {image}")
        previews.add(path.resolve())

    for figure in curated:
        figure_id = figure["id"]
        source = by_id.get(figure_id)
        if source is None:
            raise ValueError(f"{CURATED.name}: {figure_id} is missing from {MANIFEST.name}")
        for field in ("category", "doi", "label", "tags"):
            if source[field] != figure[field]:
                raise ValueError(f"{figure_id}: {field} differs between {CURATED.name} and {MANIFEST.name}")

    orphans = sorted(
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / IMAGE_PATH).rglob("*")
        if path.suffix.lower() == ".webp" and path.is_file() and path.resolve() not in previews
    )
    if orphans:
        raise ValueError(f"Orphan WebP previews: {', '.join(orphans)}")
    print(f"Validated {len(figures)} source figures, {len(curated)} curated figures, and resource URLs.")


def webp_preview_size(path):
    try:
        with path.open("rb") as image:
            header = image.read(30)
    except OSError:
        return None
    if header[:4] != b"RIFF" or header[8:12] != b"WEBP":
        return None

    # The first chunk carries the dimensions without decoding the image.
    chunk = header[12:16]
    if chunk == b"VP8X" and len(header) >= 30:
        return 1 + int.from_bytes(header[24:27], "little"), 1 + int.from_bytes(header[27:30], "little")
    if chunk == b"VP8L" and len(header) >= 25 and header[20] == 0x2F:
        bits = int.from_bytes(header[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8 " and len(header) >= 30 and header[23:26] == b"\x9d\x01\x2a":
        width = int.from_bytes(header[26:28], "little") & 0x3FFF
        height = int.from_bytes(header[28:30], "little") & 0x3FFF
        if width and height:
            return width, height
    return None


def preview_sizes(figures):
    return {
        figure["image"]: size
        for figure in figures
        if (size := webp_preview_size(ROOT / figure["image"])) is not None
    }


def write_gallery_views(data):
    figures = data["figures"]
    (DATA_DIR / "figures.js").write_text(
        "window.GALLERY_DATA = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
        "window.GALLERY_DATA.image_sizes = " + json.dumps(preview_sizes(figures), separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    versions = {
        asset: sha256((ROOT / asset).read_bytes()).hexdigest()[:8]
        for asset in ("assets/gallery.css", "data/figures.js", "assets/gallery.js")
    }
    index = ROOT / "index.html"
    page = index.read_text(encoding="utf-8")
    for asset, version in versions.items():
        page = re.sub(
            rf'((?:href|src)="{re.escape(asset)})(?:\?v=[^"#]*)?"',
            rf'\1?v={version}"',
            page,
        )
    index.write_text(page, encoding="utf-8")
    wall_dir = DOCS_DIR / "topics"
    wall_dir.mkdir(parents=True, exist_ok=True)
    links = []
    for category in SELECTED:
        selected = [fig for fig in figures if fig["category"] == category]
        if not selected:
            continue
        filename = f"{category}.md"
        links.append((category, filename, len(selected)))
        lines = [
            f"# {category}", "", "[返回图墙索引](../index.md) · [打开网页图库](../../index.html)",
            "", f"共 {len(selected)} 张论文图例。", "",
        ]
        for fig in selected:
            title = fig["figure_title"].replace("[", "（").replace("]", "）").replace("\n", " ")
            source = " ".join(filter(None, (fig["journal"], fig.get("version"))))
            image_link = fig.get("original_label") or ("原图所在页" if fig.get("pdf_crop") else "原始图片")
            attribution = f"[{fig['paper']}]({fig['paper_url']}) · [{image_link}]({fig['original']}) · [CC BY 4.0]({fig['license']})"
            if fig.get("license_evidence"):
                attribution += f" · [许可出处]({fig['license_evidence']})"
            lines += [
                f"## {fig['label']} · {title}", "",
                f"![{fig['label']}|680](../../{fig['image']})", "",
                f"{fig['author']} · *{source}* · {fig['year']}  ",
                attribution, "",
            ]
        (wall_dir / filename).write_text("\n".join(lines) + "\n", encoding="utf-8")
    paper_count = len({fig["doi"].lower() for fig in figures})
    lines = [
        "# 类脑计算科研图谱 · 图墙", "",
        "[项目首页](../README.md) · [网页图库](../index.html) · [资源索引](resources.md)", "",
        f"{data['created']} 收录快照包含 {len(figures)} 张图例，来自 {paper_count} 篇论文。", "",
        "## 研究主题", "",
    ]
    lines += [f"- [{category}](topics/{filename}) · {count} 张" for category, filename, count in links]
    lines += [
        "", "[来源清单](../data/sources.json)记录每张图例的 DOI、图号、图注、原图链接及文章级许可。", "",
    ]
    (DOCS_DIR / "index.md").write_text("\n".join(lines), encoding="utf-8")
    write_resources(figures, versions["assets/gallery.css"])
    write_local_gallery()


def resource_text(parts, as_html):
    text = []
    for part in parts:
        if isinstance(part, str):
            text.append(html.escape(part) if as_html else part)
            continue
        link = part["url"]
        require_https(link, RESOURCES.name)
        label = part["label"]
        if as_html:
            icon = '<svg class="icon" aria-hidden="true"><use href="#icon-link"/></svg>'
            text.append(f'<a class="resource-link" href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">{html.escape(label)}{icon}</a>')
        else:
            text.append(f"[{label}]({link})")
    return "".join(text)


def write_resources(figures, css_version):
    groups = read_json(RESOURCES, list)
    markdown = [
        "# 科研图片资源索引", "",
        "收录可浏览或检索科研论文图、学术图例及科研插画的网站与图集。资源类型不同，具体内容和许可请查看各自页面。", "",
        "[网页资源导航](../resources.html) · [网页图库](../index.html) · [主题图墙](index.md)", "",
    ]
    menu = []
    sections = []
    for group in groups:
        section_id = html.escape(group["id"])
        title = html.escape(group["title"])
        menu.append(f'<a href="#{section_id}">{title}</a>')
        section = [f'<section id="{section_id}" class="resource-section">', f"<h2>{title}</h2>"]
        markdown.extend([f"## {group['title']}", ""])
        if section_id == "illustrations":
            markdown.extend(["本节主要收录示意插画和图标。", ""])
        markdown.extend(["| 资源 | 收录内容 |", "| --- | --- |"])
        section.append('<ul class="resource-list">')
        for row in group["rows"]:
            name, description = row["name"], row["description"]
            section.extend([
                '<li class="resource-row">',
                f'  <div class="resource-name">{resource_text(name, True)}</div>',
                f"  <p>{resource_text(description, True)}</p>",
                "</li>",
            ])
            markdown.append(f"| {resource_text(name, False)} | {resource_text(description, False)} |")
        section.extend(["</ul>", "</section>"])
        sections.append("\n".join(section))
        markdown.append("")
    menu.extend(['<a href="#topics">主题图墙</a>', '<a href="#sources">图谱资料</a>'])
    topics = []
    for category in SELECTED:
        selected = [fig for fig in figures if fig["category"] == category]
        if selected:
            thumb = html.escape(selected[0]["image"])
            topics.append(
                f'<a class="resource-theme" href="index.html?topic={quote(category)}">'
                f'<img src="{thumb}" alt="" width="240" height="120" loading="lazy" decoding="async">'
                f'<span class="theme-label"><span>{html.escape(category)}</span>'
                f'<span class="topic-count">{len(selected)} 张</span>'
                '<svg class="icon" aria-hidden="true"><use href="#icon-link"/></svg></span></a>'
            )
    markdown.extend(["## 来源与许可", "", "外部图集和素材站中的作品许可见原始页面。[来源清单](../data/sources.json) · [选录清单](../data/curated-figures.json)", ""])
    (DOCS_DIR / "resources.md").write_text("\n".join(markdown), encoding="utf-8")
    template = Template((ROOT / "tools/resources.template.html").read_text(encoding="utf-8"))
    (ROOT / "resources.html").write_text(template.substitute(
        css_version=css_version,
        menu="\n          ".join(menu), sections="\n\n".join(sections), topics="\n            ".join(topics),
    ), encoding="utf-8")


def write_local_gallery():
    local_dir = ROOT / "local"
    manifest = local_dir / "sources.json"
    if not manifest.is_file():
        return

    figures = json.loads(manifest.read_text(encoding="utf-8"))["figures"]
    (local_dir / "figures.js").write_text(
        'window.GALLERY_DATA.image_prefix = "../";\n'
        "window.GALLERY_DATA.local_figures = " + json.dumps(figures, ensure_ascii=False) + ";\n"
        "window.GALLERY_DATA.local_image_sizes = " + json.dumps(preview_sizes(figures), separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    page = (ROOT / "index.html").read_text(encoding="utf-8")
    page = re.sub(r'((?:href|src)=")(assets/|data/|docs/)', r'\1../\2', page)
    page = page.replace('<head>', '<head>\n  <meta name="robots" content="noindex">', 1)
    gallery_script = '<script defer src="../assets/gallery.js'
    page = page.replace(gallery_script, '<script defer src="figures.js"></script>\n  ' + gallery_script, 1)
    page = page.replace('<title>类脑计算科研图谱</title>', '<title>类脑计算科研图谱 · 本地全量</title>', 1)
    page = page.replace('id="atlas-title">类脑计算科研图谱<', 'id="atlas-title">类脑计算科研图谱 · 本地全量<', 1)
    page = page.replace('href="resources.html#topics"', 'href="../resources.html#topics"', 1)
    page = page.replace('<a href="resources.html">站外资源</a>', '<a href="audit.md">素材核验记录</a>', 1)
    (local_dir / "index.html").write_text(page, encoding="utf-8")


def collect():
    (ROOT / IMAGE_PATH).mkdir(parents=True, exist_ok=True)
    jobs = [(category, pmcid) for category, ids in SELECTED.items() for pmcid in ids]
    figures = []
    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        future_jobs = {pool.submit(article, category, pmcid): (category, pmcid) for category, pmcid in jobs}
        for future in concurrent.futures.as_completed(future_jobs):
            category, pmcid = future_jobs[future]
            try:
                found = future.result()
                figures.extend(found)
                print(f"ARTICLE {pmcid} {len(found)} figures", flush=True)
            except Exception as exc:
                failures.append({"stage": "article", "id": pmcid, "error": str(exc)})
                print(f"SKIP {pmcid}: {exc}", flush=True)

    order = {pmcid: number for number, (_, pmcid) in enumerate(jobs)}

    def figure_order(figure):
        number = re.search(r"\d+", figure["label"])
        return (
            figure["category"] != FOCUS_TOPIC,
            "extended" in figure["label"].lower(),
            int(number.group()) if number else 999,
            order[figure["pmcid"]],
        )

    figures.sort(key=figure_order)
    curated = curated_figures()
    figures = merge_curated(figures, curated)
    download_images(figures, failures)
    return write_snapshot(figures, SELECTED)


def merge_curated(existing, curated):
    return sorted(
        [*curated, *(figure for figure in existing if not figure.get("curated"))],
        key=lambda figure: figure["category"] != FOCUS_TOPIC,
    )


def download_images(figures, failures):
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        future_images = {pool.submit(save_image, fig): fig for fig in figures}
        for number, future in enumerate(concurrent.futures.as_completed(future_images), start=1):
            fig = future_images[future]
            try:
                future.result()
            except Exception as exc:
                failures.append({"stage": "image", "id": fig["id"], "error": str(exc)})
                print(f"IMAGE SKIP {fig['id']}: {exc}", flush=True)
            if number % 25 == 0 or number == len(figures):
                print(f"IMAGES {number}/{len(figures)}", flush=True)
    if failures or not figures:
        raise SystemExit(f"Collection incomplete ({len(failures)} failures); the previous snapshot was kept.")


def write_snapshot(figures, selected):
    snapshot_date = date.today().isoformat()
    data = {"created": snapshot_date, "figures": figures}
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log = {
        "date": snapshot_date, "selected": selected,
        "curated_sources": sorted({fig["doi"] for fig in figures if fig.get("curated")}),
        "failures": [],
    }
    (DATA_DIR / "collection-log.json").write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="Validate the checked-in manifests and previews offline.")
    modes.add_argument("--from-manifest", action="store_true", help="Rebuild the gallery and walls offline from data/sources.json.")
    modes.add_argument("--update-curated", action="store_true", help="Add the selected figures from data/curated-figures.json to the existing snapshot.")
    args = parser.parse_args()
    if args.check:
        try:
            check_manifests()
        except ValueError as exc:
            parser.exit(1, f"Validation failed: {exc}\n")
        return
    if args.from_manifest:
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        for figure in data["figures"]:
            if not (ROOT / figure["image"]).is_file():
                raise SystemExit(f"Missing preview: {figure['image']}")
    elif args.update_curated:
        existing = json.loads(MANIFEST.read_text(encoding="utf-8"))["figures"]
        recorded = json.loads((DATA_DIR / "collection-log.json").read_text(encoding="utf-8"))
        try:
            curated = curated_figures()
        except ValueError as exc:
            parser.exit(1, f"Invalid curated figures: {exc}\n")
        download_images(curated, [])
        data = write_snapshot(merge_curated(existing, curated), recorded["selected"])
    else:
        data = collect()
    write_gallery_views(data)
    print(f"Built gallery and walls for {len(data['figures'])} figures.")


if __name__ == "__main__":
    main()

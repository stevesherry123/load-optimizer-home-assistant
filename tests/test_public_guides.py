"""Release and navigation checks for the public guides. No network required."""

import json
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components/load_optimizer"
DOCS = ROOT / "docs"


class PublicGuidesTests(unittest.TestCase):
    def test_feature_heading_matches_manifest(self):
        version = json.loads((COMPONENT / "manifest.json").read_text())["version"]
        if not re.fullmatch(r"\d+\.\d+\.\d+", version):
            self.skipTest("Prerelease builds may keep the stable README")
        readme = (ROOT / "README.md").read_text()
        self.assertIn(f"## What's new in {version}", readme.splitlines())

    def test_local_links_and_headings(self):
        for page in [*ROOT.glob("*.md"), *DOCS.rglob("*.md")]:
            prose = re.sub(r"^```.*?^```", "", page.read_text(), flags=re.M | re.S)
            for link in re.findall(r"\[[^\]]*\]\(([^)]+)\)", prose):
                url = urlsplit(link)
                if url.scheme or url.netloc:
                    continue
                target = page.parent / unquote(url.path) if url.path else page
                with self.subTest(page=page.name, link=link):
                    self.assertTrue(target.is_file(), target)
                    if url.fragment and target.suffix == ".md":
                        headings = re.findall(r"^#+ (.+)$", target.read_text(), re.M)
                        anchors = {
                            re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
                            for title in headings
                        }
                        self.assertIn(unquote(url.fragment), anchors)

    def test_reference_entities_have_source_evidence(self):
        guide = (DOCS / "entities.md").read_text()
        entities = re.findall(r"`(\w+)\.load_optimizer_1_(\w+)`", guide)
        self.assertTrue(entities)
        dashboard = (COMPONENT / "dashboard.yaml").read_text()
        for domain, key in entities:
            with self.subTest(domain=domain, key=key):
                source = (COMPONENT / f"{domain}.py").read_text()
                if domain == "sensor":
                    self.assertIn(f"sensor.load_optimizer_1_{key}", dashboard)
                elif domain == "time":
                    self.assertIn('f"overnight_{key}"', source)
                    self.assertIn(f'"{key.removeprefix("overnight_")}"', source)
                else:
                    self.assertIn(f'"{key}"', source)

    def test_documented_actions_exist(self):
        services = (COMPONENT / "services.yaml").read_text()
        known = set(re.findall(r"^(\w+):", services, re.M))
        for page in [ROOT / "README.md", *DOCS.glob("*.md")]:
            for action in re.findall(r"`load_optimizer\.(\w+)`", page.read_text()):
                with self.subTest(page=page.name, action=action):
                    self.assertIn(action, known)

    def test_setup_labels_and_illustrations(self):
        import xml.etree.ElementTree as ET

        labels = json.loads((COMPONENT / "translations/en.json").read_text())
        setup = labels["config"]["step"]
        guide = (DOCS / "setup-walkthrough.md").read_text()
        for key in ("instances_yaml", "tariff_price_unit"):
            self.assertIn(setup["learned_appliance"]["data"][key], guide)
        self.assertIn(setup["appliance_review"]["title"], guide)
        for image in (DOCS / "images").glob("*.svg"):
            self.assertEqual(ET.parse(image).getroot().tag, "{http://www.w3.org/2000/svg}svg")

    def test_screenshots_are_linked_and_described(self):
        referenced = set()
        for name in ("gallery.md", "setup-walkthrough.md"):
            page = (DOCS / name).read_text()
            for alt, path in re.findall(r"!\[([^\]]*)\]\((images/[^)]+\.jpg)\)", page):
                self.assertTrue(alt.strip(), path)
                image = DOCS / path
                self.assertTrue(image.read_bytes().startswith(b"\xff\xd8\xff"), path)
                referenced.add(image)
        self.assertTrue(referenced)
        self.assertEqual(referenced, set((DOCS / "images").glob("*.jpg")))

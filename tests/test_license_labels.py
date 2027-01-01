import unittest

from license_labels import canonical_license_name, normalize_license_url


class LicenseLabelTests(unittest.TestCase):
    def test_cc_by_versions_are_normalized_to_canonical_names(self):
        for version in ("2.0", "2.5", "3.0", "4.0"):
            with self.subTest(version=version):
                value = f"http://creativecommons.org/licenses/by/{version}"
                self.assertEqual(normalize_license_url(value), f"https://creativecommons.org/licenses/by/{version}/")
                self.assertEqual(canonical_license_name(value), f"CC BY {version}")

    def test_cc0_and_public_domain_mark_have_canonical_names(self):
        self.assertEqual(canonical_license_name("https://creativecommons.org/publicdomain/zero/1.0/"), "CC0 1.0")
        self.assertEqual(canonical_license_name("https://creativecommons.org/publicdomain/mark/1.0/"), "Public Domain Mark 1.0")

    def test_restrictive_or_untrusted_urls_are_rejected(self):
        for value in (
            "https://creativecommons.org/licenses/by-nc/4.0/",
            "https://creativecommons.org/licenses/by-sa/4.0/",
            "https://creativecommons.org/licenses/by-nd/4.0/",
            "https://evil.example/licenses/by/4.0/",
            "http://localhost/licenses/by/4.0/",
            "",
        ):
            with self.subTest(value=value):
                self.assertEqual(normalize_license_url(value), "")
                self.assertEqual(canonical_license_name(value), "")


if __name__ == "__main__":
    unittest.main()

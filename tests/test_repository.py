from pathlib import Path
import re
import unittest


PROJECT = Path(__file__).resolve().parents[1]


class FirmwareImageTests(unittest.TestCase):
    def test_firmware_images_do_not_contain_machine_specific_paths(self):
        images = sorted((PROJECT / "images").glob("*.bin"))
        self.assertTrue(images, "No firmware images found")
        for image in images:
            with self.subTest(image=image.name):
                strings = re.findall(rb"[\x20-\x7e]{8,}", image.read_bytes())
                for value in strings:
                    value = re.sub(rb"https?://[^\s]+", b"", value)
                    self.assertIsNone(
                        re.search(rb"(?i)[a-z]:[\\/]|/(?:Users|home)/", value),
                        f"Absolute host path in {image.name}: {value!r}",
                    )


if __name__ == "__main__":
    unittest.main()

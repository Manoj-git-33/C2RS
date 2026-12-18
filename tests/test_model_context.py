import json
import unittest

from core.model_context import ModelContextBuilder


class ModelContextBuilderTests(unittest.TestCase):
    def test_removes_only_none_and_empty_strings(self):
        value = {
            "none_value": None,
            "empty_text": "",
            "empty_list": [],
            "empty_map": {},
            "is_pointer": False,
            "count": 0,
            "nested": {"missing": None, "enabled": False, "items": [None, "", 0, 1]},
        }
        self.assertEqual(
            ModelContextBuilder._remove_empty_metadata(value),
            {
                "empty_list": [],
                "empty_map": {},
                "is_pointer": False,
                "count": 0,
                "nested": {"enabled": False, "items": [None, "", 0, 1]},
            },
        )

    def test_json_section_is_valid_compact_json(self):
        section = ModelContextBuilder.json_section(
            "Analysis", {"functions": ["main"], "risks": [], "pointers": False}
        )
        payload = section.split("```json\n", 1)[1].rsplit("\n```", 1)[0]
        self.assertEqual(
            json.loads(payload), {"functions": ["main"], "risks": [], "pointers": False}
        )
        self.assertNotIn(": ", payload)

    def test_source_is_not_truncated_or_modified(self):
        source = "int main(void) {\n    return 0;\n}\n"
        section = ModelContextBuilder.code_section("C Source", source, "c")
        self.assertIn(source, section)

    def test_compose_joins_context_blocks(self):
        prompt = ModelContextBuilder.compose(
            "test",
            ModelContextBuilder.text_section("A", "one"),
            ModelContextBuilder.text_section("B", "two"),
        )
        self.assertEqual(prompt, "A:\none\n\nB:\ntwo")


if __name__ == "__main__":
    unittest.main()

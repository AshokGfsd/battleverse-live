import unittest
import ai_director as ai
class DirectorTests(unittest.TestCase):
    def test_config(self):
        self.assertEqual(ai.config({})["provider"],"ollama")
        self.assertEqual(ai.config({"url":"http://100.64.1.2:11434"})["url"],"http://100.64.1.2:11434")
        for url in ("http://169.254.169.254","http://example.com","https://user:pass@example.com","https://example.com?key=abc"):
            with self.assertRaises(ValueError):ai.config({"url":url})
    def test_allowlist(self):
        self.assertIsNone(ai.parse_answer('{"commentary":"Close match!","next_mode":"shell"}')["next_mode"])
        self.assertEqual(ai.parse_answer('{"commentary":"Close match!","next_mode":"bomb"}')["next_mode"],"bomb")
        with self.assertRaises(ValueError):ai.parse_answer("not JSON")
    def test_state(self):
        self.assertIsNone(ai.game_state({"phase":"running","mode":"invalid"}))
        s=ai.game_state({"phase":"running","mode":"thread","battle":1,"players":[{"name":"A","alive":True,"wins":1},{"name":"B","alive":False,"wins":0}]})
        self.assertEqual(s["players"][0]["wins"],1)
    def test_key_private(self):
        d=ai.Director();d.change({"action":"ai_save","config":{},"api_key":"private-test-key"})
        self.assertNotIn("private-test-key",str(d.public()))
        d.change({"action":"ai_enable","enabled":True})
        self.assertTrue(d.enabled)
        d.change({"action":"ai_save","config":{},"api_key":""})
        self.assertFalse(d.enabled)
        self.assertEqual(d.key,"private-test-key")
    def test_expired_output(self):
        d=ai.Director();d.enabled=True;d.output={"run":"run","expires":0,"commentary":"old","id":1}
        self.assertIsNone(d.payload("run"))
if __name__=="__main__":unittest.main()

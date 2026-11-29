# tests/test_tokenizer.py

import unittest
from dice.tokenizer import Tokenizer, TokenType, TokenizerError


class TestTokenizer(unittest.TestCase):

    def test_basic_expression(self):
        expr = "((1d3+1d2)+2d5)**2/3"
        tokens = Tokenizer(expr).tokenize()
        
        self.assertGreater(len(tokens), 0)
        self.assertEqual(tokens[-1].type, TokenType.EOF)

    def test_dice_token(self):
        tokens = Tokenizer("2d20").tokenize()
        expected = [
            (TokenType.NUMBER, "2"),
            (TokenType.D, "d"),
            (TokenType.NUMBER, "20"),
            (TokenType.EOF, ""),
        ]
        actual = [(t.type, t.value) for t in tokens]
        self.assertEqual(actual, expected)

    def test_invalid_character(self):
        with self.assertRaises(TokenizerError):
            Tokenizer("2d20 @ 5").tokenize()

    def test_korean_dice_tokens(self):
        # 'ㅇ', 'ㄷ', '디'가 모두 TokenType.D로 인식되는지 확인
        cases = ["1ㅇ20", "1ㄷ6", "1디100", "ㅇ20", "ㄷ6", "디10"]
        for expr in cases:
            tokens = Tokenizer(expr).tokenize()
            d_tokens = [t for t in tokens if t.type == TokenType.D]
            self.assertEqual(len(d_tokens), 1, f"Failed for {expr}")
            self.assertEqual(d_tokens[0].value, "d")



if __name__ == "__main__":
    unittest.main()
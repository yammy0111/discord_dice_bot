# tests/test_add_card_autocomplete.py

import sys
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, MagicMock
import tempfile
import discord

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
sys.path = [p for p in sys.path if "카드 뽑기 봇" not in p]

import cogs.deck as cogs_deck
from cogs.deck import DeckCog
from deck.manager import DeckManager


class TestAddCardAutocomplete(unittest.TestCase):
    def setUp(self):
        self.tmp_db = Path(tempfile.mktemp('.sqlite3'))
        self.dm = DeckManager(db_path=self.tmp_db)
        cogs_deck.deck_manager = self.dm
        self.bot = MagicMock()
        self.cog = DeckCog(self.bot)
        self.user_id = 123456789

    def tearDown(self):
        if self.tmp_db.exists():
            try:
                self.tmp_db.unlink()
            except OSError:
                pass

    def _drive_coro(self, coro):
        try:
            coro.send(None)
        except StopIteration as e:
            return e.value
        raise RuntimeError("Coroutine did not finish in single yield")

    def test_autocomplete_from_other_decks(self):
        # 덱1 (현재 활성 덱)
        d1 = self.dm.create_deck(self.user_id, "덱1")
        d1.add_card("불꽃발사", 1, "불꽃을 발사합니다")

        # 덱2 (다른 덱)
        ok, msg, d2 = self.dm.add_new_deck(self.user_id, "덱2", set_active=False)
        self.assertTrue(ok)
        assert d2 is not None
        d2.add_card("얼음장벽", 2, "얼음으로 방어합니다")
        d2.add_card("번개강타", 3, "번개를 내리칩니다")

        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock()
        interaction.user.id = self.user_id

        # 1. 빈 검색어 -> 다른 덱의 카드가 우선 추천
        choices = self._drive_coro(self.cog.other_deck_cards_autocomplete(interaction, ""))
        names = [c.value for c in choices]
        self.assertIn("얼음장벽", names)
        self.assertIn("번개강타", names)
        # 선택지 라벨에 덱 이름과 코스트가 표기되는지 확인
        labels = [c.name for c in choices]
        ice_label = next(l for l in labels if "얼음장벽" in l)
        self.assertIn("덱2", ice_label)
        self.assertIn("코스트 2", ice_label)

        # 2. 검색어 매칭 ("얼음")
        choices_filtered = self._drive_coro(self.cog.other_deck_cards_autocomplete(interaction, "얼음"))
        self.assertEqual(len(choices_filtered), 1)
        self.assertEqual(choices_filtered[0].value, "얼음장벽")

        # 3. 쉼표 입력 중 자동완성 ("불꽃, 얼")
        choices_comma = self._drive_coro(self.cog.other_deck_cards_autocomplete(interaction, "불꽃, 얼"))
        self.assertEqual(len(choices_comma), 1)
        self.assertEqual(choices_comma[0].value, "불꽃, 얼음장벽")

    def test_add_card_inherits_other_deck_attributes_when_omitted(self):
        # 다른 덱에 이미 카드가 있을 때 코스트/설명 생략 시 기존 정보 상속
        self.dm.create_deck(self.user_id, "기본")
        d_main = self.dm.get_deck_by_name(self.user_id, "기본")

        ok, msg, d_sub = self.dm.add_new_deck(self.user_id, "서브덱", set_active=False)
        d_sub.add_card("마법화살", 3, "마법 화살 3발 발사")

        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock()
        interaction.user.id = self.user_id
        interaction.response = MagicMock()
        interaction.response.send_message = AsyncMock()

        self._drive_coro(self.cog.add_card.callback(self.cog, interaction, "마법화살", "", ""))
        card = d_main.original_cards[0]
        self.assertEqual(card.name, "마법화살")
        self.assertEqual(card.cost, 3)
        self.assertEqual(card.description, "마법 화살 3발 발사")

    def test_same_deck_autocomplete(self):
        # 현재 덱에만 카드가 있어도 자동완성 목록에 등장
        d_main = self.dm.create_deck(self.user_id, "단일덱")
        d_main.add_card("회복포션", 1, "체력을 10 회복합니다")

        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock()
        interaction.user.id = self.user_id

        choices = self._drive_coro(self.cog.other_deck_cards_autocomplete(interaction, "회복"))
        self.assertEqual(len(choices), 1)
        self.assertEqual(choices[0].value, "회복포션")
        self.assertIn("단일덱", choices[0].name)

    def test_comma_only_when_names_only(self):
        # 1. 코스트나 설명 없이 이름만 쉼표로 나열했을 때 -> 다중 카드 등록
        self.dm.create_deck(self.user_id, "기본")
        d_main = self.dm.get_deck_by_name(self.user_id, "기본")

        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock()
        interaction.user.id = self.user_id
        interaction.response = MagicMock()
        interaction.response.send_message = AsyncMock()

        self._drive_coro(self.cog.add_card.callback(self.cog, interaction, "카드A, 카드B, 카드C", "", ""))
        self.assertEqual(len(d_main.original_cards), 3)
        self.assertEqual([c.name for c in d_main.original_cards], ["카드A", "카드B", "카드C"])

        # 2. 코스트나 설명이 함께 주어졌을 때 -> 쉼표가 있어도 1장의 카드로 취급
        self._drive_coro(self.cog.add_card.callback(self.cog, interaction, "콤보, 스킬", "2", "설명"))
        self.assertEqual(len(d_main.original_cards), 4)
        fourth_card = d_main.original_cards[3]
        self.assertEqual(fourth_card.name, "콤보, 스킬")
        self.assertEqual(fourth_card.cost, 2)
        self.assertEqual(fourth_card.description, "설명")



if __name__ == "__main__":
    unittest.main()

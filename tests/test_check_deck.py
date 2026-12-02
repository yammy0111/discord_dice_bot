# tests/test_check_deck.py

import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock
import discord

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
sys.path = [p for p in sys.path if "카드 뽑기 봇" not in p]

import cogs.deck as cogs_deck
from cogs.deck import DeckCog
from deck.manager import DeckManager


class TestCheckDeck(unittest.TestCase):
    def setUp(self):
        self.tmp_db = Path(tempfile.mktemp(".sqlite3"))
        self.dm = DeckManager(db_path=self.tmp_db)
        cogs_deck.deck_manager = self.dm
        self.bot = MagicMock()
        self.cog = DeckCog(self.bot)
        self.self_id = 111111
        self.target_id = 222222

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

    def _make_interaction(self, user_id: int, display_name: str):
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user = MagicMock(spec=discord.User)
        interaction.user.id = user_id
        interaction.user.display_name = display_name
        interaction.user.mention = f"<@{user_id}>"
        interaction.response = MagicMock()
        interaction.response.send_message = AsyncMock()
        return interaction

    def _make_user(self, user_id: int, display_name: str):
        user = MagicMock(spec=discord.User)
        user.id = user_id
        user.display_name = display_name
        user.mention = f"<@{user_id}>"
        return user

    def test_check_deck_defaults_to_self(self):
        d_self = self.dm.create_deck(self.self_id, "내덱")
        d_self.add_card("화염구", 2, "피해를 줍니다")

        interaction = self._make_interaction(self.self_id, "본인유저")
        self._drive_coro(self.cog.check_deck.callback(self.cog, interaction))

        call_kwargs = interaction.response.send_message.call_args.kwargs
        embed = call_kwargs["embed"]
        self.assertEqual(embed.title, "본인유저님의 덱 정보")
        self.assertFalse(call_kwargs["ephemeral"])

    def test_check_deck_for_target_user(self):
        d_self = self.dm.create_deck(self.self_id, "내덱")
        d_self.add_card("내카드", 1, "")

        d_target = self.dm.create_deck(self.target_id, "상대덱")
        d_target.add_card("빙결창", 3, "대상을 얼립니다")

        interaction = self._make_interaction(self.self_id, "본인유저")
        target_user = self._make_user(self.target_id, "상대유저")

        self._drive_coro(
            self.cog.check_deck.callback(
                self.cog, interaction, 대상=target_user, 상세=True, 비밀=True
            )
        )

        call_kwargs = interaction.response.send_message.call_args.kwargs
        embed = call_kwargs["embed"]
        self.assertEqual(embed.title, "상대유저님의 덱 정보")
        self.assertTrue(call_kwargs["ephemeral"])
        field_values = "\n".join(f.value for f in embed.fields if f.value)
        self.assertIn("빙결창", field_values)
        self.assertIn("대상을 얼립니다", field_values)
        self.assertNotIn("내카드", field_values)

    def test_check_deck_target_empty(self):
        interaction = self._make_interaction(self.self_id, "본인유저")
        target_user = self._make_user(self.target_id, "빈덱유저")

        self._drive_coro(
            self.cog.check_deck.callback(self.cog, interaction, 대상=target_user)
        )

        call_args = interaction.response.send_message.call_args
        self.assertIn(target_user.mention, call_args.args[0])
        self.assertTrue(call_args.kwargs["ephemeral"])


if __name__ == "__main__":
    unittest.main()

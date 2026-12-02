from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from deck import (
    Card,
    SpecialCard,
    deck_manager,
    format_card_display,
    format_cost,
    format_special_card_display,
    parse_card_input,
)
from utils.logger import setup_logger


logger = setup_logger("DeckCog")


def make_compact_card_label(card: Card) -> str:
    desc = f' "{card.description}"' if card.description else ""
    return f"[{card.name}] ({card.cost}){desc}"


def make_choice_name(card: Card, index: int) -> str:
    label = f"{index + 1}. {make_compact_card_label(card)}"
    return label if len(label) <= 100 else f"{label[:97]}..."


def describe_delta(value: float, up_word: str, down_word: str) -> str:
    if value > 0:
        return f"{format_cost(value)} {up_word}"
    if value < 0:
        return f"{format_cost(abs(value))} {down_word}"
    return "변동되지 않았습니다"


class ConfirmView(discord.ui.View):
    """실행 전 사용자 확인을 받기 위한 버튼 View."""

    def __init__(self, author_id: int):
        super().__init__(timeout=60)
        self.author_id = author_id
        self.value: bool | None = None

    def disable_buttons(self) -> None:
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.disabled = True

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "[오류] 명령어를 입력한 사용자만 선택할 수 있습니다.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="확인", style=discord.ButtonStyle.primary)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.value = True
        self.disable_buttons()
        self.stop()
        await interaction.response.defer()

    @discord.ui.button(label="취소", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.value = False
        self.disable_buttons()
        self.stop()
        await interaction.response.edit_message(
            content="[안내] 작업이 취소되었습니다.", view=self
        )

    async def on_timeout(self):
        self.disable_buttons()


class DeckCog(commands.Cog, name="카드 덱"):
    """카드 덱 및 패, 코스트 관리를 위한 디스코드 슬래시 명령어 모음."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # --- 자동완성 (Autocomplete) ---
    async def hand_card_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """사용자의 현재 패에 있는 카드를 자동완성 목록으로 제공합니다.

        동일한 이름이라도 코스트가 다르면 각각 선택할 수 있도록 제공합니다.
        """
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck or not deck.hand:
            return []

        choices = []
        lowered = current.lower()
        for index, card in enumerate(deck.hand):
            if lowered in card.name.lower() or current.strip() in str(card.cost):
                choices.append(
                    app_commands.Choice(
                        name=make_choice_name(card, index),
                        value=f"hand:{index}",
                    )
                )

        return choices[:25]

    async def all_deck_cards_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """사용자의 등록된 원본 덱에 있는 모든 카드를 자동완성 목록으로 제공합니다."""
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck or not deck.original_cards:
            return []

        unique_names: list[str] = []
        for card in deck.original_cards:
            if card.name not in unique_names:
                unique_names.append(card.name)

        choices = []
        for name in unique_names:
            if current.lower() in name.lower():
                choices.append(app_commands.Choice(name=name, value=name))

        return choices[:25]

    async def remaining_deck_cards_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """사용자의 현재 남은 덱에 있는 카드를 자동완성 목록으로 제공합니다."""
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck:
            return []

        # 덱에 카드가 남아있으면 남은 덱(deck.cards), 비어있으면 원본 덱(deck.original_cards) 참조
        cards_source = deck.cards if deck.cards else deck.original_cards
        if not cards_source:
            return []

        choices = []
        lowered = current.lower()
        for index, card in enumerate(cards_source):
            if lowered in card.name.lower() or current.strip() in str(card.cost):
                choices.append(
                    app_commands.Choice(
                        name=make_choice_name(card, index),
                        value=f"deck:{index}" if deck.cards else card.name,
                    )
                )

        return choices[:25]

    async def special_cards_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """사용자의 보유 특수 카드를 자동완성 목록으로 제공합니다."""
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck or not deck.special_cards:
            return []

        choices = []
        lowered = current.lower()
        for c in deck.special_cards:
            if lowered in c.name.lower():
                label = f"{c.name} (코스트 {c.cost})"
                if len(label) > 100:
                    label = f"{label[:97]}..."
                choices.append(app_commands.Choice(name=label, value=c.name))

        return choices[:25]

    async def user_decks_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """사용자가 보유한 모든 덱 목록을 자동완성으로 제공합니다."""
        decks = deck_manager.get_all_decks(interaction.user.id)
        if not decks:
            return []

        active_name = deck_manager.get_active_deck_name(interaction.user.id)
        choices = []
        lowered = current.lower()
        for name, deck in decks.items():
            if lowered in name.lower():
                tag = " [사용 중]" if name == active_name else ""
                label = f"{name}{tag} (덱 {len(deck.original_cards)}장)"
                if len(label) > 100:
                    label = f"{label[:97]}..."
                choices.append(app_commands.Choice(name=label, value=name))

        return choices[:25]

    async def other_deck_cards_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """사용자의 덱(현재 덱 및 다른 덱)에 등록되어 있는 카드들을 자동완성 목록으로 제공합니다."""
        decks = deck_manager.get_all_decks(interaction.user.id)
        if not decks:
            return []

        active_name = deck_manager.get_active_deck_name(interaction.user.id)
        # 쉼표로 여러 개를 입력 중일 수 있으므로 마지막 입력 단어 기준 필터링
        sub_current = current.split(",")[-1].strip() if "," in current else current.strip()
        lowered = sub_current.lower()

        # 카드 정보 수집 (card_name -> list of (cost, desc, deck_name))
        card_info_map: dict[str, list[tuple[int, str, str]]] = {}

        # 1. 다른 덱 카드 수집
        for d_name, d in decks.items():
            if d_name == active_name:
                continue
            for card in d.original_cards:
                entries = card_info_map.setdefault(card.name, [])
                if not any(c == card.cost and deck_n == d_name for c, _, deck_n in entries):
                    entries.append((card.cost, card.description, d_name))

        # 2. 현재 활성 덱 카드 수집 (동일한 덱이어도 자동완성 지원)
        active_deck = decks.get(active_name)
        if active_deck:
            for card in active_deck.original_cards:
                entries = card_info_map.setdefault(card.name, [])
                if not any(c == card.cost and deck_n == active_name for c, _, deck_n in entries):
                    entries.append((card.cost, card.description, active_name))

        choices = []
        for c_name, entries in card_info_map.items():
            if not lowered or lowered in c_name.lower():
                for c_cost, c_desc, d_name in entries:
                    tag = f"[{d_name}]" if d_name != active_name else f"[{d_name} (현재 덱)]"
                    label = f"{c_name} (코스트 {c_cost}) {tag}"
                    if len(label) > 100:
                        label = f"{label[:97]}..."

                    # 쉼표 구분 입력 지원
                    if "," in current:
                        prefix = current.rsplit(",", 1)[0]
                        fill_value = f"{prefix}, {c_name}"
                    else:
                        fill_value = c_name

                    if len(fill_value) <= 100:
                        choices.append(app_commands.Choice(name=label, value=fill_value))

        return choices[:25]




    # --- 슬래시 명령어 ---

    @app_commands.command(name="덱생성", description="새로운 카드 덱을 생성합니다.")
    async def create_deck(self, interaction: discord.Interaction):
        user_id = interaction.user.id
        deck = deck_manager.get_deck(user_id)
        if deck:
            prompt = (
                f"[확인] {interaction.user.mention}님은 이미 덱을 보유하고 있습니다. "
                f"(현재 덱: {len(deck.cards)}/9장, 패: {len(deck.hand)}/9장, 코스트: {format_cost(deck.current_cost)}/{deck.max_cost})\n"
                "기존 덱을 삭제하고 새로운 덱을 생성하시겠습니까?"
            )
        else:
            prompt = f"[확인] {interaction.user.mention}님의 새로운 카드 덱을 생성하시겠습니까?"

        view = ConfirmView(author_id=user_id)
        await interaction.response.send_message(prompt, view=view, ephemeral=True)
        await view.wait()

        if view.value is True:
            deck_manager.create_deck(user_id)
            logger.info(f"덱 생성: {interaction.user.name} ({user_id})")
            await interaction.edit_original_response(
                content=f"{interaction.user.mention}님의 새로운 덱이 생성되었습니다. '/카드추가' 명령어로 카드를 넣어보세요.",
                view=view,
            )
        elif view.value is None:
            await interaction.edit_original_response(
                content="[안내] 응답 시간이 초과되어 덱 생성이 취소되었습니다.",
                view=view,
            )

    @app_commands.command(name="덱목록", description="보유 중인 모든 덱 목록과 현재 사용 중인 덱을 확인합니다.")
    @app_commands.describe(비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)")
    async def list_decks(
        self, interaction: discord.Interaction, 비밀: bool = False
    ):
        decks = deck_manager.get_all_decks(interaction.user.id)
        if not decks:
            await interaction.response.send_message(
                "[안내] 생성된 덱이 없습니다. 먼저 '/덱생성' 또는 '/덱추가'로 덱을 만들어주세요.",
                ephemeral=True,
            )
            return

        active_name = deck_manager.get_active_deck_name(interaction.user.id)
        lines = []
        for name, d in decks.items():
            is_active = (name == active_name)
            tag = " [현재 사용 중]" if is_active else ""
            lines.append(
                f"- **{name}**{tag}\n"
                f"  등록 덱: {len(d.original_cards)}/{d.MAX_DECK_SIZE}장 | "
                f"남은 덱: {len(d.cards)}/{d.MAX_DECK_SIZE}장 | "
                f"패: {len(d.hand)}/{d.MAX_HAND_SIZE}장 | "
                f"코스트: {format_cost(d.current_cost)}/{d.max_cost} | "
                f"특수 카드: {len(d.special_cards)}장"
            )

        embed = discord.Embed(
            title=f"{interaction.user.display_name}님의 덱 목록 ({len(decks)}/{deck_manager.MAX_USER_DECKS}개)",
            description="\n\n".join(lines),
            color=discord.Color.teal(),
        )
        await interaction.response.send_message(embed=embed, ephemeral=비밀)

    @app_commands.command(name="덱선택", description="사용할 덱을 선택하여 활성화합니다.")
    @app_commands.describe(
        덱이름="활성화할 덱의 이름 (자동완성 지원)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    @app_commands.autocomplete(덱이름=user_decks_autocomplete)
    async def select_deck(
        self, interaction: discord.Interaction, 덱이름: str, 비밀: bool = False
    ):
        target_name = 덱이름.strip()
        success, msg, deck = deck_manager.switch_deck(interaction.user.id, target_name)
        if success and deck:
            logger.info(f"덱 선택: {interaction.user.name} -> {target_name}")
            await interaction.response.send_message(
                f"{interaction.user.mention}님의 활성 덱이 '{deck.name}'(으)로 전환되었습니다.\n"
                f"- 등록 덱: {len(deck.original_cards)}/{deck.MAX_DECK_SIZE}장 | "
                f"남은 덱: {len(deck.cards)}/{deck.MAX_DECK_SIZE}장 | "
                f"패: {len(deck.hand)}/{deck.MAX_HAND_SIZE}장 | "
                f"코스트: {format_cost(deck.current_cost)}/{deck.max_cost}",
                ephemeral=비밀,
            )
        else:
            await interaction.response.send_message(f"[오류] {msg}", ephemeral=True)

    @app_commands.command(
        name="덱추가",
        description=f"새로운 이름의 덱을 생성합니다. (최대 {deck_manager.MAX_USER_DECKS}개)",
    )
    @app_commands.describe(
        덱이름="생성할 새로운 덱의 이름",
        선택="생성 후 바로 이 덱을 활성화할지 여부 (기본값: True)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    async def add_deck(
        self,
        interaction: discord.Interaction,
        덱이름: str,
        선택: bool = True,
        비밀: bool = False,
    ):
        target_name = 덱이름.strip()
        if not target_name:
            await interaction.response.send_message(
                "[오류] 생성할 덱 이름을 입력해주세요.", ephemeral=True
            )
            return

        success, msg, deck = deck_manager.add_new_deck(
            interaction.user.id, target_name, set_active=선택
        )
        if success and deck:
            logger.info(f"덱 추가: {interaction.user.name} -> {target_name} (활성화: {선택})")
            active_info = " (현재 활성 덱으로 전환됨)" if 선택 else ""
            await interaction.response.send_message(
                f"{interaction.user.mention}님의 새로운 덱 '{deck.name}'이(가) 생성되었습니다{active_info}.\n"
                f"'/카드추가' 명령어로 카드를 등록해보세요.",
                ephemeral=비밀,
            )
        else:
            await interaction.response.send_message(f"[오류] {msg}", ephemeral=True)

    @app_commands.command(name="덱삭제", description="보유 중인 특정 덱을 삭제합니다. (최소 1개 유지)")
    @app_commands.describe(
        덱이름="삭제할 덱의 이름 (자동완성 지원)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    @app_commands.autocomplete(덱이름=user_decks_autocomplete)
    async def delete_deck(
        self, interaction: discord.Interaction, 덱이름: str, 비밀: bool = False
    ):
        target_name = 덱이름.strip()
        success, msg, new_active = deck_manager.delete_deck(
            interaction.user.id, target_name
        )
        if success:
            logger.info(f"덱 삭제: {interaction.user.name} -> {target_name}")
            switch_info = (
                f"\n- 현재 활성 덱이 '{new_active}'(으)로 변경되었습니다."
                if new_active
                else ""
            )
            await interaction.response.send_message(
                f"{interaction.user.mention}님의 '{target_name}' 덱을 삭제했습니다.{switch_info}",
                ephemeral=비밀,
            )
        else:
            await interaction.response.send_message(f"[오류] {msg}", ephemeral=True)

    @app_commands.command(name="덱이름변경", description="기존 덱의 이름을 변경합니다.")
    @app_commands.describe(
        기존이름="이름을 변경할 덱의 기존 이름 (자동완성 지원)",
        새이름="새로 지정할 덱의 이름",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    @app_commands.autocomplete(기존이름=user_decks_autocomplete)
    async def rename_deck(
        self,
        interaction: discord.Interaction,
        기존이름: str,
        새이름: str,
        비밀: bool = False,
    ):
        old_name = 기존이름.strip()
        new_name = 새이름.strip()
        success, msg = deck_manager.rename_deck(
            interaction.user.id, old_name, new_name
        )
        if success:
            logger.info(
                f"덱 이름 변경: {interaction.user.name} -> {old_name} -> {new_name}"
            )
            await interaction.response.send_message(
                f"{interaction.user.mention}님의 덱 이름이 '{old_name}'에서 '{new_name}'(으)로 변경되었습니다.",
                ephemeral=비밀,
            )
        else:
            await interaction.response.send_message(f"[오류] {msg}", ephemeral=True)

    @app_commands.command(
        name="카드추가",
        description="덱에 새로운 카드를 추가합니다. (쉼표로 여러 개 매칭 가능, 최대 9장)",
    )
    @app_commands.describe(
        이름="추가할 카드 이름 목록 (쉼표 구분, 예: 불꽃, 얼음, 번개)",
        코스트="각 카드의 소모 코스트 목록 (쉼표 구분, 예: 1, 2, 3 / 생략 시 0 또는 다른 덱의 코스트)",
        설명="각 카드의 설명 목록 (쉼표 구분, 예: 불꽃 발사, 얼림 / 생략 시 없음 또는 다른 덱의 설명)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    @app_commands.autocomplete(이름=other_deck_cards_autocomplete)
    async def add_card(
        self,
        interaction: discord.Interaction,
        이름: str,
        코스트: str = "",
        설명: str = "",
        비밀: bool = False,
    ):
        deck = deck_manager.get_or_create_deck(interaction.user.id)
        # 카드 이름 목록 파싱
        # 규칙: 쉼표(,)를 통한 다중 카드 입력은 카드 '이름'만 있을 때(즉, 코스트와 설명이 모두 생략되었을 때)에만 작동
        # 코스트나 설명이 함께 입력되어 있다면 이름에 포함된 쉼표도 단순 텍스트로 보거나 단일 카드 추가로 처리하여 1장으로 등록합니다.
        if 코스트.strip() or 설명.strip():
            raw_names = [이름.strip()] if 이름.strip() else []
        else:
            raw_names = [n.strip() for n in 이름.split(",") if n.strip()]

        if not raw_names:
            await interaction.response.send_message(
                "[오류] 추가할 카드 이름을 최소 1개 이상 입력해주세요.",
                ephemeral=True,
            )
            return

        available_slots = deck.MAX_DECK_SIZE - len(deck.original_cards)
        if available_slots <= 0:
            await interaction.response.send_message(
                f"[오류] 덱이 가득 찼습니다. (최대 {deck.MAX_DECK_SIZE}장) 더 이상 카드를 추가할 수 없습니다.",
                ephemeral=True,
            )
            return

        # 다른 덱 및 현재 덱에 이미 존재하는 카드 정보 미리 조회 (생략 시 기본값으로 복사하기 위함)
        all_user_decks = deck_manager.get_all_decks(interaction.user.id)
        other_cards_lookup: dict[str, tuple[int, str]] = {}
        for d_name, other_d in all_user_decks.items():
            for card in other_d.original_cards:
                if card.name not in other_cards_lookup:
                    other_cards_lookup[card.name] = (card.cost, card.description)

        n_cards = len(raw_names)
        parsed_costs: list[int] = []
        parsed_descs: list[str] = []

        if n_cards == 1 and (코스트.strip() or 설명.strip()):
            # 단일 카드이면서 코스트나 설명이 입력된 경우
            if 코스트.strip():
                try:
                    c_val = int(코스트.strip())
                    parsed_costs.append(max(0, c_val))
                except ValueError:
                    default_cost = other_cards_lookup.get(raw_names[0], (0, ""))[0]
                    parsed_costs.append(default_cost)
            else:
                default_cost = other_cards_lookup.get(raw_names[0], (0, ""))[0]
                parsed_costs.append(default_cost)

            if 설명.strip():
                parsed_descs.append(설명.strip())
            else:
                default_desc = other_cards_lookup.get(raw_names[0], (0, ""))[1]
                parsed_descs.append(default_desc)
        else:
            # 카드 '이름'만 있을 때 (여러 장 쉼표 입력 포함): 기존 정보가 있으면 상속, 없으면 0 / ""
            for c_name in raw_names:
                default_cost, default_desc = other_cards_lookup.get(c_name, (0, ""))
                parsed_costs.append(default_cost)
                parsed_descs.append(default_desc)



        added_cards: list[Card] = []
        for i in range(min(n_cards, available_slots)):
            c_name = raw_names[i]
            c_cost = parsed_costs[i]
            c_desc = parsed_descs[i]
            deck.add_card(c_name, c_cost, c_desc)
            added_cards.append(Card(c_name, c_cost, c_desc))

        deck_manager.save_deck(interaction.user.id)
        logger.info(f"카드 추가: {interaction.user.name} -> {added_cards}")

        if len(raw_names) == 1 and len(added_cards) == 1:
            c = added_cards[0]
            msg = (
                f"카드가 덱에 추가되었습니다:\n"
                f"{format_card_display(c.name, c.cost, c.description)}\n"
                f"- 현재 덱: {len(deck.cards)}/{deck.MAX_DECK_SIZE}장"
            )
        else:
            lines = []
            for c in added_cards:
                lines.append(format_card_display(c.name, c.cost, c.description))
            added_str = "\n\n".join(lines)
            msg = f"카드 {len(added_cards)}장이 덱에 추가되었습니다:\n{added_str}\n- 현재 덱: {len(deck.cards)}/{deck.MAX_DECK_SIZE}장"
            if len(added_cards) < len(raw_names):
                msg += f"\n(덱 최대 매수 {deck.MAX_DECK_SIZE}장 제한으로 인해 {len(raw_names) - len(added_cards)}장은 추가되지 않았습니다.)"

        await interaction.response.send_message(msg, ephemeral=비밀)

    @app_commands.command(
        name="임시카드추가",
        description="전투 중 패에만 임시 카드를 추가합니다. (사용하거나 덱 초기화 시 소멸, 패 최대 9장)",
    )
    @app_commands.describe(
        이름="추가할 임시 카드 이름 목록 (쉼표 구분, 예: 임시불꽃, 포션)",
        코스트="각 카드의 소모 코스트 목록 (쉼표 구분, 예: 1, 2 / 생략 시 0)",
        설명="각 카드의 설명 목록 (쉼표 구분, 예: 이번 턴만 사용 가능 / 생략 시 없음)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    async def add_temp_card(
        self,
        interaction: discord.Interaction,
        이름: str,
        코스트: str = "",
        설명: str = "",
        비밀: bool = False,
    ):
        deck = deck_manager.get_or_create_deck(interaction.user.id)
        raw_names = [n.strip() for n in 이름.split(",") if n.strip()]

        if not raw_names:
            await interaction.response.send_message(
                "[오류] 추가할 임시 카드 이름을 최소 1개 이상 입력해주세요.",
                ephemeral=True,
            )
            return

        available_slots = deck.MAX_HAND_SIZE - len(deck.hand)
        if available_slots <= 0:
            await interaction.response.send_message(
                f"[오류] 패가 가득 찼습니다. (최대 {deck.MAX_HAND_SIZE}장) 더 이상 임시 카드를 추가할 수 없습니다.",
                ephemeral=True,
            )
            return

        raw_costs = [c.strip() for c in 코스트.split(",") if c.strip()] if 코스트 else []
        raw_descs = [d.strip() for d in 설명.split(",") if d.strip()] if 설명 else []

        n_cards = len(raw_names)
        parsed_costs: list[int] = []
        for i in range(n_cards):
            if i < len(raw_costs):
                try:
                    c_val = int(raw_costs[i])
                    parsed_costs.append(max(0, c_val))
                except ValueError:
                    parsed_costs.append(0)
            else:
                parsed_costs.append(0)

        parsed_descs: list[str] = []
        for i in range(n_cards):
            if i < len(raw_descs):
                parsed_descs.append(raw_descs[i])
            else:
                parsed_descs.append("")

        added_cards: list[Card] = []
        for i in range(min(n_cards, available_slots)):
            c_name = raw_names[i]
            c_cost = parsed_costs[i]
            c_desc = parsed_descs[i]
            temp_card = deck.add_temp_card(c_name, c_cost, c_desc)
            if temp_card:
                added_cards.append(temp_card)

        deck_manager.save_deck(interaction.user.id)
        logger.info(f"임시 카드 추가: {interaction.user.name} -> {added_cards}")

        if len(raw_names) == 1 and len(added_cards) == 1:
            c = added_cards[0]
            msg = (
                f"임시 카드가 패에 추가되었습니다:\n"
                f"{format_card_display(c.name, c.cost, c.description)}\n"
                f"- 현재 패: {len(deck.hand)}/{deck.MAX_HAND_SIZE}장 (사용하거나 전투 종료/덱초기화 시 소멸)"
            )
        else:
            lines = [
                format_card_display(c.name, c.cost, c.description)
                for c in added_cards
            ]
            added_str = "\n\n".join(lines)
            msg = (
                f"임시 카드 {len(added_cards)}장이 패에 추가되었습니다:\n"
                f"{added_str}\n"
                f"- 현재 패: {len(deck.hand)}/{deck.MAX_HAND_SIZE}장 (사용하거나 전투 종료/덱초기화 시 소멸)"
            )
            if len(added_cards) < len(raw_names):
                msg += f"\n(패 최대 매수 {deck.MAX_HAND_SIZE}장 제한으로 인해 {len(raw_names) - len(added_cards)}장은 추가되지 않았습니다.)"

        await interaction.response.send_message(msg, ephemeral=비밀)

    @app_commands.command(name="카드제거", description="덱에서 원하는 카드를 1장 제거합니다.")
    @app_commands.describe(
        카드이름="제거할 카드 이름 (자동완성 지원)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    @app_commands.autocomplete(카드이름=all_deck_cards_autocomplete)
    async def remove_card(
        self, interaction: discord.Interaction, 카드이름: str, 비밀: bool = False
    ):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck or not deck.original_cards:
            await interaction.response.send_message(
                "[안내] 등록된 덱 카드가 없습니다. 먼저 '/카드추가'로 카드를 넣어주세요.",
                ephemeral=True,
            )
            return

        target_name = 카드이름.strip()
        removed_card = next(
            (card for card in deck.original_cards if card.name == target_name),
            None,
        )
        if not removed_card:
            await interaction.response.send_message(
                f"[오류] 덱에 '{target_name}' 카드가 등록되어 있지 않습니다.",
                ephemeral=True,
            )
            return

        removed_display = format_card_display(
            removed_card.name, removed_card.base_cost, removed_card.description
        )
        deck.remove_card(target_name)
        deck_manager.save_deck(interaction.user.id)
        logger.info(f"카드 제거: {interaction.user.name} -> {target_name}")

        await interaction.response.send_message(
            f"{interaction.user.mention}님의 덱에서 카드를 제거했습니다:\n"
            f"{removed_display}\n"
            f"- 현재 덱: {len(deck.original_cards)}/{deck.MAX_DECK_SIZE}장",
            ephemeral=비밀,
        )

    @app_commands.command(name="카드뽑기", description="덱에서 카드를 뽑아 패로 가져옵니다. (패 최대 9장)")
    @app_commands.describe(
        장수="뽑을 카드의 장수 (기본값: 1)",
        대상="카드를 뽑을 대상 유저 (기본값: 본인)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    async def draw_card(
        self,
        interaction: discord.Interaction,
        장수: int = 1,
        대상: discord.User | None = None,
        비밀: bool = False,
    ):
        target_user = 대상 if 대상 is not None else interaction.user
        deck = deck_manager.get_deck(target_user.id)
        if not deck:
            if target_user.id == interaction.user.id:
                await interaction.response.send_message(
                    "[안내] 먼저 '/덱생성' 명령어로 덱을 생성해주세요.", ephemeral=True
                )
            else:
                await interaction.response.send_message(
                    f"[안내] {target_user.mention}님의 생성된 덱이 없습니다.", ephemeral=True
                )
            return

        if 장수 <= 0:
            await interaction.response.send_message(
                "[오류] 카드는 1장 이상 뽑아야 합니다.", ephemeral=True
            )
            return

        if deck.is_hand_full():
            await interaction.response.send_message(
                f"[오류] {target_user.mention}님의 패가 가득 찼습니다. (최대 {deck.MAX_HAND_SIZE}장) 더 이상 카드를 뽑을 수 없습니다.",
                ephemeral=True,
            )
            return

        if not deck.cards and not deck.original_cards:
            await interaction.response.send_message(
                f"[안내] {target_user.mention}님의 덱에 등록된 카드가 없습니다. 먼저 '/카드추가'로 카드를 등록해주세요.",
                ephemeral=True,
            )
            return

        drawn, refilled = deck.draw_card(장수)
        deck_manager.save_deck(target_user.id)
        drawn_str = "\n\n".join(
            format_card_display(c.name, c.cost, c.description) for c in drawn
        )
        logger.info(
            f"카드 드로우: {interaction.user.name} -> {target_user.name}에게 {len(drawn)}장 (초기화 여부: {refilled})"
        )

        if target_user.id == interaction.user.id:
            msg = f"{interaction.user.mention}님이 카드를 {len(drawn)}장 뽑았습니다.\n"
        else:
            msg = f"{interaction.user.mention}님이 {target_user.mention}님의 카드를 {len(drawn)}장 뽑았습니다.\n"

        msg += f"- 뽑은 카드:\n{drawn_str}\n"
        msg += (
            f"- 남은 덱: {len(deck.cards)}/{deck.MAX_DECK_SIZE}장 | "
            f"현재 패: {len(deck.hand)}/{deck.MAX_HAND_SIZE}장 | "
            f"보유 코스트: {format_cost(deck.current_cost)}/{deck.max_cost}"
        )

        if refilled:
            msg += "\n[안내] 덱이 고갈되어 패는 그대로 두고 덱을 초기화하여 다시 뽑았습니다."

        if len(drawn) < 장수:
            msg += f"\n(패 제한으로 인해 {len(drawn)}장만 뽑혔습니다.)"

        await interaction.response.send_message(msg, ephemeral=비밀)

    @app_commands.command(
        name="카드가져오기",
        description="남은 덱에서 원하는 카드를 직접 지정하여 패로 가져옵니다.",
    )
    @app_commands.describe(
        카드이름="가져올 카드의 이름 또는 목록 번호 (자동완성 지원)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    @app_commands.autocomplete(카드이름=remaining_deck_cards_autocomplete)
    async def fetch_card(
        self, interaction: discord.Interaction, 카드이름: str, 비밀: bool = False
    ):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck:
            await interaction.response.send_message(
                "[안내] 먼저 '/덱생성' 명령어로 덱을 생성해주세요.", ephemeral=True
            )
            return

        if deck.is_hand_full():
            await interaction.response.send_message(
                f"[오류] 패가 가득 찼습니다. (최대 {deck.MAX_HAND_SIZE}장) 더 이상 카드를 패로 가져올 수 없습니다.",
                ephemeral=True,
            )
            return

        if not deck.cards and not deck.original_cards:
            await interaction.response.send_message(
                "[안내] 덱에 등록된 카드가 없습니다. 먼저 '/카드추가'로 카드를 등록해주세요.",
                ephemeral=True,
            )
            return

        # 자동완성 값 파싱: 'deck:인덱스' 또는 일반 '이름'
        target_name = 카드이름.strip()
        deck_index: int | None = None
        target_cost: int | None = None
        if target_name.startswith("deck:") and target_name[5:].isdigit():
            deck_index = int(target_name[5:])
        elif ":" in target_name:
            parts = target_name.rsplit(":", 1)
            if parts[1].strip().isdigit():
                target_name = parts[0].strip()
                target_cost = int(parts[1].strip())

        if deck_index is not None and deck.cards and 0 <= deck_index < len(deck.cards):
            success, reason, card, refilled = deck.fetch_card_from_deck_at(deck_index)
        else:
            success, reason, card, refilled = deck.fetch_card_from_deck(
                target_name, target_cost=target_cost
            )

        if success and card:
            deck_manager.save_deck(interaction.user.id)
            logger.info(
                f"카드 직접 가져오기: {interaction.user.name} -> '{card.name}' ({card.cost}) (초기화 여부: {refilled})"
            )
            card_box = format_card_display(card.name, card.cost, card.description)
            msg = (
                f"{interaction.user.mention}님이 덱에서 카드를 가져왔습니다:\n{card_box}\n"
                f"- 남은 덱: {len(deck.cards)}/{deck.MAX_DECK_SIZE}장 | "
                f"현재 패: {len(deck.hand)}/{deck.MAX_HAND_SIZE}장 | "
                f"보유 코스트: {format_cost(deck.current_cost)}/{deck.max_cost}"
            )
            if refilled:
                msg += "\n[안내] 덱이 고갈되어 패는 그대로 두고 덱을 초기화하여 카드를 가져왔습니다."
            await interaction.response.send_message(msg, ephemeral=비밀)
        else:
            await interaction.response.send_message(f"[오류] {reason}", ephemeral=True)

    @app_commands.command(name="패확인", description="현재 내 손(패)에 있는 카드 목록과 코스트를 확인합니다.")
    @app_commands.describe(
        상세="카드의 상세 설명(효과)을 함께 표시할지 여부 (기본값: False, 비표시)",
        비밀="나에게만 패를 표시할지 여부 (기본값: False, 공개)",
    )
    async def check_hand(
        self,
        interaction: discord.Interaction,
        상세: bool = False,
        비밀: bool = False,
    ):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck:
            await interaction.response.send_message(
                "[안내] 먼저 '/덱생성' 명령어로 덱을 생성해주세요.", ephemeral=True
            )
            return

        hand_cards = deck.current_hand()
        if not hand_cards:
            hand_display = "(패가 비어 있습니다. '/카드뽑기'로 카드를 뽑아보세요.)"
        else:
            blocks = []
            for i, card in enumerate(hand_cards):
                card_str = format_card_display(
                    card.name, card.cost, card.description, show_detail=상세
                )
                blocks.append(f"{i + 1}. {card_str}")
            sep = "\n\n" if 상세 else "\n"
            hand_display = sep.join(blocks)

        embed = discord.Embed(
            title=f"{interaction.user.display_name}님의 패 정보 ({len(hand_cards)}/{deck.MAX_HAND_SIZE}장)",
            color=discord.Color.blue(),
        )
        embed.add_field(
            name="보유 코스트",
            value=f"{format_cost(deck.current_cost)} / {deck.max_cost}",
            inline=False,
        )
        embed.add_field(
            name="패 목록",
            value=hand_display,
            inline=False,
        )

        await interaction.response.send_message(embed=embed, ephemeral=비밀)

    # --- 팀 및 아군 연동 슬래시 명령어 ---

    @app_commands.command(name="팀설정", description="서버 내에서 내가 소속될 팀을 설정합니다.")
    @app_commands.describe(
        팀이름="소속될 팀의 이름 (예: 레드팀, 블루팀, A팀 등)"
    )
    async def set_team(self, interaction: discord.Interaction, 팀이름: str):
        if not interaction.guild_id:
            await interaction.response.send_message(
                "[오류] 팀 기능은 서버 내에서만 사용할 수 있습니다.", ephemeral=True
            )
            return

        clean_team = 팀이름.strip()
        if not clean_team:
            await interaction.response.send_message(
                "[오류] 팀 이름을 입력해주세요.", ephemeral=True
            )
            return

        deck_manager.set_user_team(interaction.guild_id, interaction.user.id, clean_team)
        logger.info(f"팀 설정: {interaction.user.name} -> {clean_team}")
        await interaction.response.send_message(
            f"{interaction.user.mention}님의 소속 팀이 '{clean_team}'(으)로 설정되었습니다.",
            ephemeral=False,
        )

    @app_commands.command(name="팀탈퇴", description="현재 소속된 팀에서 탈퇴합니다.")
    async def leave_team(self, interaction: discord.Interaction):
        if not interaction.guild_id:
            await interaction.response.send_message(
                "[오류] 팀 기능은 서버 내에서만 사용할 수 있습니다.", ephemeral=True
            )
            return

        current_team = deck_manager.get_user_team(interaction.guild_id, interaction.user.id)
        if not current_team:
            await interaction.response.send_message(
                "[안내] 현재 소속된 팀이 없습니다.", ephemeral=True
            )
            return

        deck_manager.leave_user_team(interaction.guild_id, interaction.user.id)
        logger.info(f"팀 탈퇴: {interaction.user.name} -> {current_team}")
        await interaction.response.send_message(
            f"{interaction.user.mention}님이 '{current_team}' 팀에서 탈퇴했습니다.",
            ephemeral=False,
        )

    @app_commands.command(
        name="아군패확인",
        description="같은 팀 아군의 패와 코스트를 확인합니다. (비밀로 확인 가능)",
    )
    @app_commands.describe(
        아군="패와 코스트를 확인할 같은 팀 유저",
        상세="카드의 상세 설명(효과)을 함께 표시할지 여부 (기본값: False, 비표시)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: True, 비밀)",
    )
    async def check_ally_hand(
        self,
        interaction: discord.Interaction,
        아군: discord.User,
        상세: bool = False,
        비밀: bool = True,
    ):
        if not interaction.guild_id:
            await interaction.response.send_message(
                "[오류] 팀 기능은 서버 내에서만 사용할 수 있습니다.", ephemeral=True
            )
            return

        if 아군.id == interaction.user.id:
            # 본인 패 확인 호출과 동일하게 처리
            await self.check_hand(interaction, 상세=상세, 비밀=비밀)
            return

        my_team = deck_manager.get_user_team(interaction.guild_id, interaction.user.id)
        ally_team = deck_manager.get_user_team(interaction.guild_id, 아군.id)

        if not my_team:
            await interaction.response.send_message(
                "[오류] 먼저 '/팀설정'으로 팀을 지정해야 아군의 패를 확인할 수 있습니다.",
                ephemeral=True,
            )
            return

        if not ally_team or my_team != ally_team:
            await interaction.response.send_message(
                f"[오류] {아군.mention}님은 같은 팀('{my_team}')이 아닙니다.",
                ephemeral=True,
            )
            return

        ally_deck = deck_manager.get_deck(아군.id)
        if not ally_deck:
            await interaction.response.send_message(
                f"[안내] 아군 {아군.mention}님의 생성된 덱이 없습니다.", ephemeral=True
            )
            return

        hand_cards = ally_deck.current_hand()
        if not hand_cards:
            hand_display = "(패가 비어 있습니다.)"
        else:
            blocks = []
            for i, card in enumerate(hand_cards):
                card_str = format_card_display(
                    card.name, card.cost, card.description, show_detail=상세
                )
                blocks.append(f"{i + 1}. {card_str}")
            sep = "\n\n" if 상세 else "\n"
            hand_display = sep.join(blocks)

        proxy_status = (
            "허용됨" if deck_manager.is_proxy_play_enabled(interaction.guild_id, 아군.id) else "비활성화"
        )

        embed = discord.Embed(
            title=f"아군 {아군.display_name}님의 패 정보 ({len(hand_cards)}/{ally_deck.MAX_HAND_SIZE}장)",
            description=f"소속 팀: **{my_team}** | 대신 플레이: **{proxy_status}**",
            color=discord.Color.teal(),
        )
        embed.add_field(
            name="보유 코스트",
            value=f"{format_cost(ally_deck.current_cost)} / {ally_deck.max_cost}",
            inline=False,
        )
        embed.add_field(
            name="패 목록",
            value=hand_display,
            inline=False,
        )

        await interaction.response.send_message(embed=embed, ephemeral=비밀)

    @app_commands.command(
        name="대신플레이설정",
        description="같은 팀 아군이 내 패의 카드를 대신 사용할 수 있도록 허용할지 설정합니다. (기본: 비활성화)",
    )
    @app_commands.describe(
        허용="대신 플레이 허용 여부 (True: 허용, False: 비활성화)"
    )
    async def set_proxy_play(self, interaction: discord.Interaction, 허용: bool):
        if not interaction.guild_id:
            await interaction.response.send_message(
                "[오류] 팀 기능은 서버 내에서만 사용할 수 있습니다.", ephemeral=True
            )
            return

        deck_manager.set_proxy_play(interaction.guild_id, interaction.user.id, 허용)
        logger.info(f"대신 플레이 설정: {interaction.user.name} -> {허용}")
        status_text = "활성화(허용)" if 허용 else "비활성화"
        await interaction.response.send_message(
            f"{interaction.user.mention}님의 대신 플레이 기능이 **{status_text}**되었습니다.\n"
            + ("이제 같은 팀 아군이 '/대신카드사용'으로 내 카드를 대신 사용할 수 있습니다." if 허용 else "아군이 내 카드를 대신 사용할 수 없습니다."),
            ephemeral=False,
        )

    @app_commands.command(
        name="대신카드사용",
        description="대신 플레이가 켜진 같은 팀 아군의 패에서 카드를 1장 대신 사용합니다.",
    )
    @app_commands.describe(
        아군="카드를 대신 사용할 아군 유저",
        카드이름="사용할 아군 카드의 이름 또는 패 번호 (예: 1 또는 카드이름)"
    )
    async def use_ally_card(
        self,
        interaction: discord.Interaction,
        아군: discord.User,
        카드이름: str,
    ):
        if not interaction.guild_id:
            await interaction.response.send_message(
                "[오류] 팀 기능은 서버 내에서만 사용할 수 있습니다.", ephemeral=True
            )
            return

        if 아군.id == interaction.user.id:
            await interaction.response.send_message(
                "[안내] 본인의 카드는 '/카드사용' 명령어를 이용해주세요.", ephemeral=True
            )
            return

        my_team = deck_manager.get_user_team(interaction.guild_id, interaction.user.id)
        ally_team = deck_manager.get_user_team(interaction.guild_id, 아군.id)

        if not my_team or my_team != ally_team:
            await interaction.response.send_message(
                f"[오류] {아군.mention}님은 같은 팀이 아닙니다.", ephemeral=True
            )
            return

        if not deck_manager.is_proxy_play_enabled(interaction.guild_id, 아군.id):
            await interaction.response.send_message(
                f"[오류] {아군.mention}님이 대신 플레이 기능을 켜지 않았습니다. (아군이 먼저 '/대신플레이설정 허용:True'를 해야 합니다.)",
                ephemeral=True,
            )
            return

        ally_deck = deck_manager.get_deck(아군.id)
        if not ally_deck:
            await interaction.response.send_message(
                f"[오류] {아군.mention}님의 덱이 없습니다.", ephemeral=True
            )
            return

        # 패 번호(1-based) 입력 지원
        target_input = 카드이름.strip()
        hand_index: int | None = None
        target_name = target_input
        target_cost: int | None = None

        if target_input.isdigit():
            idx = int(target_input) - 1
            if 0 <= idx < len(ally_deck.hand):
                hand_index = idx
        elif target_input.startswith("hand:") and target_input[5:].isdigit():
            hand_index = int(target_input[5:])
        elif ":" in target_input:
            parts = target_input.rsplit(":", 1)
            if parts[1].strip().isdigit():
                target_name = parts[0].strip()
                target_cost = int(parts[1].strip())

        if hand_index is not None:
            success, reason, card = ally_deck.use_card_at(hand_index)
        else:
            success, reason, card = ally_deck.use_card(target_name, target_cost=target_cost)

        if success and card:
            deck_manager.save_deck(아군.id)
            logger.info(
                f"대신 카드 사용: {interaction.user.name} -> {아군.name}의 '{card.name}' ({card.cost})"
            )
            card_box = format_card_display(card.name, card.cost, card.description)
            await interaction.response.send_message(
                f"{interaction.user.mention}님이 아군 {아군.mention}님의 패에서 카드를 대신 사용했습니다:\n{card_box}\n"
                f"- 아군 잔여 코스트: {format_cost(ally_deck.current_cost)}/{ally_deck.max_cost} | 남은 패: {len(ally_deck.hand)}/{ally_deck.MAX_HAND_SIZE}장",
                ephemeral=False,
            )
        else:
            if reason == "코스트가 부족합니다." and card:
                await interaction.response.send_message(
                    f"[오류] 아군의 코스트가 부족합니다. (필요: {card.cost}, 보유: {format_cost(ally_deck.current_cost)}/{ally_deck.max_cost})",
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    f"[오류] {아군.mention}님의 패에 '{target_input}' 카드가 없습니다. '/아군패확인'으로 아군의 현재 패를 확인해보세요.",
                    ephemeral=True,
                )

    @app_commands.command(name="카드사용", description="패에서 카드를 1장 사용합니다. (코스트 자동 차감)")
    @app_commands.describe(카드이름="사용할 카드의 이름 (자동완성 지원, 코스트별 개별 선택 가능)")
    @app_commands.autocomplete(카드이름=hand_card_autocomplete)
    async def use_card(
        self, interaction: discord.Interaction, 카드이름: str
    ):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck:
            await interaction.response.send_message(
                "[안내] 먼저 '/덱생성' 명령어로 덱을 생성해주세요.", ephemeral=True
            )
            return

        # 자동완성 값 파싱: 'hand:패번호' 형태이거나 일반 '이름' 형태
        target_name = 카드이름.strip()
        target_cost: int | None = None
        hand_index: int | None = None
        if target_name.startswith("hand:") and target_name[5:].isdigit():
            hand_index = int(target_name[5:])
        elif ":" in target_name:
            parts = target_name.rsplit(":", 1)
            if parts[1].strip().isdigit():
                target_name = parts[0].strip()
                target_cost = int(parts[1].strip())

        if hand_index is None and target_cost is None and deck.has_multiple_hand_variants(target_name):
            await interaction.response.send_message(
                "[안내] 패에 같은 이름의 카드가 여러 종류 있습니다. 자동완성 목록에서 사용할 카드를 선택해주세요.\n"
                f"{deck.hand_variants_text(target_name)}",
                ephemeral=True,
            )
            return

        if hand_index is not None:
            success, reason, card = deck.use_card_at(hand_index)
        else:
            success, reason, card = deck.use_card(target_name, target_cost=target_cost)
        if success and card:
            deck_manager.save_deck(interaction.user.id)
            logger.info(f"카드 사용: {interaction.user.name} -> '{card.name}' ({card.cost})")
            card_box = format_card_display(card.name, card.cost, card.description)
            await interaction.response.send_message(
                f"{interaction.user.mention}님이 패에서 카드를 사용했습니다:\n{card_box}\n"
                f"- 잔여 코스트: {format_cost(deck.current_cost)}/{deck.max_cost} | 남은 패: {len(deck.hand)}/{deck.MAX_HAND_SIZE}장",
                ephemeral=False,
            )
        else:
            if reason == "코스트가 부족합니다." and card:
                await interaction.response.send_message(
                    f"[오류] 코스트가 부족합니다. (필요: {card.cost}, 보유: {format_cost(deck.current_cost)}/{deck.max_cost})",
                    ephemeral=True,
                )
            elif "패에 코스트" in reason:
                await interaction.response.send_message(f"[오류] {reason}", ephemeral=True)
            else:
                await interaction.response.send_message(
                    f"[오류] 패에 '{target_name}' 카드가 없습니다. '/패확인'으로 현재 패를 확인해보세요.",
                    ephemeral=True,
                )

    @app_commands.command(name="카드버리기", description="패에서 카드를 1장 버립니다. (코스트 소모 없음)")
    @app_commands.describe(
        카드이름="버릴 카드의 이름 (자동완성 지원, 코스트별 개별 선택 가능)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    @app_commands.autocomplete(카드이름=hand_card_autocomplete)
    async def discard_card(
        self, interaction: discord.Interaction, 카드이름: str, 비밀: bool = False
    ):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck:
            await interaction.response.send_message(
                "[안내] 먼저 '/덱생성' 명령어로 덱을 생성해주세요.", ephemeral=True
            )
            return

        # 자동완성 값 파싱: 'hand:패번호' 형태이거나 일반 '이름' 형태
        target_name = 카드이름.strip()
        target_cost: int | None = None
        hand_index: int | None = None
        if target_name.startswith("hand:") and target_name[5:].isdigit():
            hand_index = int(target_name[5:])
        elif ":" in target_name:
            parts = target_name.rsplit(":", 1)
            if parts[1].strip().isdigit():
                target_name = parts[0].strip()
                target_cost = int(parts[1].strip())

        if hand_index is None and target_cost is None and deck.has_multiple_hand_variants(target_name):
            await interaction.response.send_message(
                "[안내] 패에 같은 이름의 카드가 여러 종류 있습니다. 자동완성 목록에서 버릴 카드를 선택해주세요.\n"
                f"{deck.hand_variants_text(target_name)}",
                ephemeral=True,
            )
            return

        if hand_index is not None:
            success, reason, card = deck.discard_card_at(hand_index)
        else:
            success, reason, card = deck.discard_card(target_name, target_cost=target_cost)

        if success and card:
            deck_manager.save_deck(interaction.user.id)
            logger.info(f"카드 버리기: {interaction.user.name} -> '{card.name}' ({card.cost})")
            card_box = format_card_display(card.name, card.cost, card.description)
            await interaction.response.send_message(
                f"{interaction.user.mention}님이 패에서 카드를 버렸습니다:\n{card_box}\n"
                f"- 남은 패: {len(deck.hand)}/{deck.MAX_HAND_SIZE}장 | 보유 코스트: {format_cost(deck.current_cost)}/{deck.max_cost}",
                ephemeral=비밀,
            )
        else:
            if "패에 코스트" in reason:
                await interaction.response.send_message(f"[오류] {reason}", ephemeral=True)
            else:
                await interaction.response.send_message(
                    f"[오류] 패에 '{target_name}' 카드가 없습니다. '/패확인'으로 현재 패를 확인해보세요.",
                    ephemeral=True,
                )


    @app_commands.command(name="덱확인", description="현재 덱에 남은 카드 목록과 장수를 확인합니다.")
    @app_commands.describe(
        대상="덱을 확인할 플레이어 (기본값: 본인)",
        상세="카드의 상세 설명(효과)을 함께 표시할지 여부 (기본값: False, 비표시)",
        비밀="나에게만 덱 정보를 표시할지 여부 (기본값: False, 공개)",
    )
    async def check_deck(
        self,
        interaction: discord.Interaction,
        대상: discord.User | None = None,
        상세: bool = False,
        비밀: bool = False,
    ):
        target_user = 대상 if 대상 is not None else interaction.user
        deck = deck_manager.get_deck(target_user.id)
        if not deck or not deck.original_cards:
            if target_user.id == interaction.user.id:
                msg = "[안내] 덱이 비어 있습니다. 먼저 '/카드추가'로 카드를 넣어주세요."
            else:
                msg = f"[안내] {target_user.mention}님의 생성되거나 등록된 덱이 없습니다."
            await interaction.response.send_message(msg, ephemeral=True)
            return

        cards = deck.current_deck()
        orig_cards = deck.registered_deck()
        display_limit = 20
        sep = "\n\n" if 상세 else "\n"
        deck_display = (
            sep.join(
                format_card_display(
                    c.name, c.cost, c.description, show_detail=상세
                )
                for c in cards[:display_limit]
            )
            if cards
            else "(고갈됨 - 뽑기 시 자동 초기화)"
        )
        if len(cards) > display_limit:
            deck_display += f"\n\n외 {len(cards) - display_limit}장..."

        orig_display = sep.join(
            format_card_display(
                c.name, c.base_cost, c.description, show_detail=상세
            )
            for c in orig_cards[:display_limit]
        )
        if len(orig_cards) > display_limit:
            orig_display += f"\n\n외 {len(orig_cards) - display_limit}장..."

        embed = discord.Embed(
            title=f"{target_user.display_name}님의 덱 정보",
            color=discord.Color.green(),
        )
        embed.add_field(
            name="보유 코스트",
            value=f"{format_cost(deck.current_cost)} / {deck.max_cost}",
            inline=True,
        )
        embed.add_field(
            name="남은 덱 카드 수", value=f"{len(cards)}/{deck.MAX_DECK_SIZE}장", inline=True
        )
        embed.add_field(
            name="현재 패 카드 수", value=f"{len(deck.hand)}/{deck.MAX_HAND_SIZE}장", inline=True
        )
        embed.add_field(name="등록된 원본 덱", value=f"{orig_display} (총 {len(orig_cards)}장)", inline=False)
        embed.add_field(name="현재 남은 덱 카드", value=deck_display, inline=False)

        await interaction.response.send_message(embed=embed, ephemeral=비밀)

    @app_commands.command(name="덱초기화", description="내 패를 모두 비우고 덱과 코스트를 처음 상태로 되돌립니다.")
    async def reset_deck(self, interaction: discord.Interaction):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck or not deck.original_cards:
            await interaction.response.send_message(
                "[안내] 생성되거나 등록된 덱이 없습니다.", ephemeral=True
            )
            return

        prompt = (
            f"[확인] 정말 덱과 패를 초기화하시겠습니까?\n"
            f"- 현재 패({len(deck.hand)}장)를 모두 비우고 덱({len(deck.original_cards)}장)을 원상복구합니다.\n"
            f"- 코스트가 기본 최대치({deck.base_max_cost})로 충전되며 전투 중 최대 코스트 변경값이 초기화됩니다."
        )
        view = ConfirmView(author_id=interaction.user.id)
        await interaction.response.send_message(prompt, view=view, ephemeral=True)
        await view.wait()

        if view.value is True:
            deck.reset_deck_and_hand()
            deck_manager.save_deck(interaction.user.id)
            logger.info(f"덱과 패 초기화: {interaction.user.name}")
            await interaction.edit_original_response(
                content="[안내] 덱과 패 초기화가 완료되었습니다.",
                view=view,
            )
            public_msg = (
                f"{interaction.user.mention}님이 덱과 패를 초기화했습니다. "
                f"패를 모두 비우고 덱을 처음 상태로 되돌렸습니다. "
                f"(현재 덱: {len(deck.cards)}/{deck.MAX_DECK_SIZE}장, 패: {len(deck.hand)}/{deck.MAX_HAND_SIZE}장, 코스트: {format_cost(deck.current_cost)}/{deck.max_cost})"
            )
            await interaction.followup.send(public_msg, ephemeral=False)
        elif view.value is None:
            await interaction.edit_original_response(
                content="[안내] 응답 시간이 초과되어 초기화가 취소되었습니다.",
                view=view,
            )

    @app_commands.command(name="덱리필", description="패는 그대로 유지하고 덱만 원래 등록된 카드로 다시 채웁니다.")
    async def refill_deck(self, interaction: discord.Interaction):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck or not deck.original_cards:
            await interaction.response.send_message(
                "[안내] 생성되거나 등록된 덱이 없습니다.", ephemeral=True
            )
            return

        deck.refill_deck()
        deck_manager.save_deck(interaction.user.id)
        logger.info(f"덱 리필: {interaction.user.name}")
        await interaction.response.send_message(
            f"{interaction.user.mention}님이 패는 그대로 두고 덱만 원래 등록된 카드로 다시 채웠습니다. (현재 덱: {len(deck.cards)}/{deck.MAX_DECK_SIZE}장, 패: {len(deck.hand)}/{deck.MAX_HAND_SIZE}장)",
            ephemeral=False,
        )

    # --- 코스트 관리 슬래시 명령어 ---

    @app_commands.command(name="코스트설정", description="기본 최대 코스트를 설정합니다. (자연수, 1 이상)")
    @app_commands.describe(최댓값="설정할 기본 최대 코스트 (자연수, 1 이상)")
    async def set_cost(self, interaction: discord.Interaction, 최댓값: int):
        deck = deck_manager.get_or_create_deck(interaction.user.id)
        if 최댓값 < 1:
            await interaction.response.send_message(
                "[오류] 최대 코스트는 1 이상의 자연수여야 합니다.", ephemeral=True
            )
            return

        deck.set_base_max_cost(최댓값)
        deck_manager.save_deck(interaction.user.id)
        logger.info(f"기본 최대 코스트 설정: {interaction.user.name} -> {최댓값}")
        await interaction.response.send_message(
            f"{interaction.user.mention}님의 기본 최대 코스트가 {최댓값}(으)로 설정되었습니다. (현재 코스트: {format_cost(deck.current_cost)}/{deck.max_cost})",
            ephemeral=False,
        )

    @app_commands.command(name="코스트변경", description="현재 코스트를 변경합니다. 양수는 회복, 음수는 감소입니다.")
    @app_commands.describe(
        수치="변경할 코스트 수치 (양수면 회복, 음수면 감소 / 소수 가능, 기본값: 1.0)",
        대상="코스트를 변경할 대상 유저 (기본값: 본인)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    async def restore_cost(
        self,
        interaction: discord.Interaction,
        수치: float = 1.0,
        대상: discord.User | None = None,
        비밀: bool = False,
    ):
        target_user = 대상 if 대상 is not None else interaction.user
        deck = deck_manager.get_or_create_deck(target_user.id)
        changed = deck.restore_cost(수치)
        deck_manager.save_deck(target_user.id)
        result_text = describe_delta(changed, "회복되었습니다", "감소했습니다")
        logger.info(
            f"코스트 증감: {interaction.user.name} -> {target_user.name} ({수치}, 실제 {changed})"
        )
        if target_user.id == interaction.user.id:
            msg = f"{interaction.user.mention}님의 코스트가 {result_text}. (현재 코스트: {format_cost(deck.current_cost)}/{deck.max_cost})"
        else:
            msg = f"{interaction.user.mention}님이 {target_user.mention}님의 코스트를 변경하여 {result_text}. (현재 코스트: {format_cost(deck.current_cost)}/{deck.max_cost})"

        await interaction.response.send_message(msg, ephemeral=비밀)

    @app_commands.command(name="최대코스트변경", description="이번 전투 동안 최대 코스트를 변경합니다. 양수는 증가, 음수는 감소입니다.")
    @app_commands.describe(수치="이번 전투 동안 변경할 최대 코스트 (양수면 증가, 음수면 감소)")
    async def add_max_cost(self, interaction: discord.Interaction, 수치: int = 1):
        deck = deck_manager.get_or_create_deck(interaction.user.id)
        changed = deck.add_max_cost(수치)
        deck_manager.save_deck(interaction.user.id)
        result_text = describe_delta(float(changed), "증가했습니다", "감소했습니다")
        logger.info(f"전투 중 최대 코스트 증감: {interaction.user.name} -> {수치} (실제 {changed})")
        await interaction.response.send_message(
            f"{interaction.user.mention}님의 이번 전투 최대 코스트가 {result_text}. (현재 최대 코스트: {deck.max_cost}, 보유 코스트: {format_cost(deck.current_cost)})",
            ephemeral=False,
        )

    @app_commands.command(name="카드코스트변경", description="패에 머무는 동안 패에 있는 특정 카드의 소모 코스트를 변경합니다.")
    @app_commands.describe(
        카드이름="패에서 변경할 카드의 이름 (자동완성 지원, 동명 카드 코스트별 선택 가능)",
        변경할코스트="새로 지정할 소모 코스트 (음이 아닌 정수, 0 이상)",
    )
    @app_commands.autocomplete(카드이름=hand_card_autocomplete)
    async def change_card_cost(
        self, interaction: discord.Interaction, 카드이름: str, 변경할코스트: int
    ):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck or not deck.hand:
            await interaction.response.send_message(
                "[안내] 현재 패가 비어 있습니다.", ephemeral=True
            )
            return

        if 변경할코스트 < 0:
            await interaction.response.send_message(
                "[오류] 카드 소모 코스트는 0 이상의 정수여야 합니다.", ephemeral=True
            )
            return

        # 자동완성 값 파싱: 'hand:패번호', '이름:코스트', 또는 '이름'
        target_name = 카드이름.strip()
        target_cost: int | None = None
        hand_index: int | None = None
        if target_name.startswith("hand:") and target_name[5:].isdigit():
            hand_index = int(target_name[5:])
        elif ":" in target_name:
            parts = target_name.rsplit(":", 1)
            if parts[1].strip().isdigit():
                target_name = parts[0].strip()
                target_cost = int(parts[1].strip())

        changed_card = None
        if hand_index is not None:
            changed_card = deck.modify_hand_card_cost_at(hand_index, 변경할코스트)
            changed = changed_card is not None
            if changed_card:
                target_name = changed_card.name
        else:
            changed_card = deck.modify_hand_card_cost(
                target_name, 변경할코스트, current_cost=target_cost
            )
            changed = changed_card is not None

        if changed:
            deck_manager.save_deck(interaction.user.id)
            logger.info(
                f"패 카드 코스트 변경: {interaction.user.name} -> {target_name} : {변경할코스트}"
            )
            orig_info = f" (기존 {target_cost})" if target_cost is not None else ""
            card_display = (
                format_card_display(
                    changed_card.name, changed_card.cost, changed_card.description
                )
                if changed_card
                else f"[{target_name}] ({변경할코스트}) \"\""
            )
            await interaction.response.send_message(
                f"{interaction.user.mention}님의 패 카드 코스트가 변경되었습니다{orig_info}:\n{card_display}",
                ephemeral=False,
            )
        else:
            await interaction.response.send_message(
                f"[오류] 패에 '{target_name}' 카드가 없습니다. '/패확인'으로 현재 패를 확인해보세요.",
                ephemeral=True,
            )

    @app_commands.command(name="카드정보", description="특정 카드의 소모 코스트와 상세 설명을 확인합니다.")
    @app_commands.describe(
        카드이름="정보를 확인할 카드의 이름",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    @app_commands.autocomplete(카드이름=all_deck_cards_autocomplete)
    async def view_card_info(
        self, interaction: discord.Interaction, 카드이름: str, 비밀: bool = False
    ):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck:
            await interaction.response.send_message(
                "[안내] 먼저 '/덱생성' 명령어로 덱을 생성해주세요.", ephemeral=True
            )
            return

        card = deck.get_card(카드이름)
        if not card:
            await interaction.response.send_message(
                f"[오류] 덱에 '{카드이름}' 카드가 등록되어 있지 않습니다.", ephemeral=True
            )
            return

        card_display = format_card_display(card.name, card.cost, card.description)
        embed = discord.Embed(
            title="카드 정보",
            description=card_display,
            color=discord.Color.purple(),
        )

        await interaction.response.send_message(embed=embed, ephemeral=비밀)


    @app_commands.command(name="카드정보설정", description="이미 등록된 카드의 설명이나 코스트를 추가/수정합니다.")
    @app_commands.describe(
        카드이름="정보를 수정할 카드의 이름",
        설명="새로 지정할 카드 설명 (생략 시 기존 설명 유지)",
        코스트="새로 지정할 기본 소모 코스트 (음이 아닌 정수, 생략 시 기존 코스트 유지)",
    )
    @app_commands.autocomplete(카드이름=all_deck_cards_autocomplete)
    async def update_card_info(
        self,
        interaction: discord.Interaction,
        카드이름: str,
        설명: str | None = None,
        코스트: int | None = None,
    ):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck or not deck.original_cards:
            await interaction.response.send_message(
                "[안내] 등록된 덱 카드가 없습니다. 먼저 '/카드추가'로 카드를 넣어주세요.",
                ephemeral=True,
            )
            return

        if 설명 is None and 코스트 is None:
            await interaction.response.send_message(
                "[오류] 설명이나 코스트 중 최소 하나는 입력해야 합니다.", ephemeral=True
            )
            return

        if 코스트 is not None and 코스트 < 0:
            await interaction.response.send_message(
                "[오류] 코스트는 0 이상의 정수여야 합니다.", ephemeral=True
            )
            return

        updated = deck.update_card_info(카드이름, cost=코스트, description=설명)
        if updated:
            deck_manager.save_deck(interaction.user.id)
            card = deck.get_card(카드이름)
            logger.info(f"카드 정보 수정: {interaction.user.name} -> {카드이름}")
            card_display = (
                format_card_display(card.name, card.cost, card.description)
                if card
                else f"[{카드이름}]"
            )
            await interaction.response.send_message(
                f"{interaction.user.mention}님의 카드 정보가 수정되었습니다:\n{card_display}",
                ephemeral=False,
            )
        else:
            await interaction.response.send_message(
                f"[오류] 덱에 '{카드이름}' 카드가 등록되어 있지 않습니다.", ephemeral=True
            )

    # --- 특수 카드 (Special Cards) 슬래시 명령어 ---

    @app_commands.command(
        name="특수카드추가",
        description="패/덱과 분리된 특수 카드(환상체 책장, E.G.O 등)를 추가합니다.",
    )
    @app_commands.describe(
        이름="추가할 특수 카드 이름 목록 (쉼표 구분, 예: 갈증, 푸리오소)",
        코스트="각 카드의 소모 코스트 목록 (쉼표 구분, 예: 2, 4 / 생략 시 0)",
        설명="각 카드의 설명 목록 (쉼표 구분, 예: 모든 적에게 피해 / 생략 시 없음)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    async def add_special_card(
        self,
        interaction: discord.Interaction,
        이름: str,
        코스트: str = "",
        설명: str = "",
        비밀: bool = False,
    ):
        deck = deck_manager.get_or_create_deck(interaction.user.id)
        raw_names = [n.strip() for n in 이름.split(",") if n.strip()]

        if not raw_names:
            await interaction.response.send_message(
                "[오류] 추가할 특수 카드 이름을 최소 1개 이상 입력해주세요.",
                ephemeral=True,
            )
            return

        raw_costs = [c.strip() for c in 코스트.split(",") if c.strip()] if 코스트 else []
        raw_descs = [d.strip() for d in 설명.split(",") if d.strip()] if 설명 else []

        n_cards = len(raw_names)
        parsed_costs: list[int] = []
        for i in range(n_cards):
            if i < len(raw_costs):
                try:
                    parsed_costs.append(max(0, int(raw_costs[i])))
                except ValueError:
                    parsed_costs.append(0)
            else:
                parsed_costs.append(0)

        parsed_descs: list[str] = []
        for i in range(n_cards):
            if i < len(raw_descs):
                parsed_descs.append(raw_descs[i])
            else:
                parsed_descs.append("")

        added_cards: list[SpecialCard] = []
        for i in range(n_cards):
            c_name = raw_names[i]
            c_cost = parsed_costs[i]
            c_desc = parsed_descs[i]
            card = deck.add_special_card(c_name, cost=c_cost, description=c_desc)
            added_cards.append(card)

        deck_manager.save_deck(interaction.user.id)
        logger.info(f"특수 카드 추가: {interaction.user.name} -> {added_cards}")

        if len(added_cards) == 1:
            c = added_cards[0]
            msg = (
                f"특수 카드가 등록되었습니다:\n"
                f"{format_special_card_display(c)}\n"
                f"- 보유 특수 카드: {len(deck.special_cards)}장"
            )
        else:
            lines = [format_special_card_display(c) for c in added_cards]
            added_str = "\n\n".join(lines)
            msg = (
                f"특수 카드 {len(added_cards)}장이 등록되었습니다:\n"
                f"{added_str}\n"
                f"- 보유 특수 카드: {len(deck.special_cards)}장"
            )

        await interaction.response.send_message(msg, ephemeral=비밀)

    @app_commands.command(name="특수카드확인", description="보유 중인 특수 카드 목록을 확인합니다.")
    @app_commands.describe(
        상세="카드의 상세 설명(효과)을 함께 표시할지 여부 (기본값: False, 비표시)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    async def check_special_cards(
        self,
        interaction: discord.Interaction,
        상세: bool = False,
        비밀: bool = False,
    ):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck or not deck.special_cards:
            await interaction.response.send_message(
                "[안내] 보유 중인 특수 카드가 없습니다. '/특수카드추가'로 카드를 등록해보세요.",
                ephemeral=True,
            )
            return

        blocks = [
            format_special_card_display(c, show_detail=상세)
            for c in deck.special_cards
        ]
        sep = "\n\n" if 상세 else "\n"
        display_text = sep.join(blocks)

        embed = discord.Embed(
            title=f"{interaction.user.display_name}님의 특수 카드 정보 (총 {len(deck.special_cards)}장)",
            color=discord.Color.gold(),
        )
        embed.add_field(
            name="보유 코스트",
            value=f"{format_cost(deck.current_cost)} / {deck.max_cost}",
            inline=False,
        )
        embed.add_field(
            name="특수 카드 목록",
            value=display_text,
            inline=False,
        )

        await interaction.response.send_message(embed=embed, ephemeral=비밀)

    @app_commands.command(name="특수카드사용", description="보유 중인 특수 카드를 1장 사용합니다. (코스트 차감)")
    @app_commands.describe(카드이름="사용할 특수 카드의 이름 (자동완성 지원)")
    @app_commands.autocomplete(카드이름=special_cards_autocomplete)
    async def use_special_card(
        self, interaction: discord.Interaction, 카드이름: str
    ):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck or not deck.special_cards:
            await interaction.response.send_message(
                "[안내] 보유 중인 특수 카드가 없습니다.", ephemeral=True
            )
            return

        target_name = 카드이름.strip()
        success, reason, card = deck.use_special_card(target_name)
        if success and card:
            deck_manager.save_deck(interaction.user.id)
            logger.info(f"특수 카드 사용: {interaction.user.name} -> {target_name}")
            card_box = format_special_card_display(card)
            await interaction.response.send_message(
                f"{interaction.user.mention}님이 특수 카드를 사용했습니다:\n{card_box}\n"
                f"- 잔여 코스트: {format_cost(deck.current_cost)}/{deck.max_cost}",
                ephemeral=False,
            )
        else:
            if reason == "코스트가 부족합니다." and card:
                await interaction.response.send_message(
                    f"[오류] 코스트가 부족합니다. (필요: {card.cost}, 보유: {format_cost(deck.current_cost)}/{deck.max_cost})",
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    f"[오류] 보유 중인 특수 카드에 '{target_name}' 카드가 없습니다. '/특수카드확인'으로 확인해보세요.",
                    ephemeral=True,
                )

    @app_commands.command(name="특수카드제거", description="보유 중인 특수 카드를 1장 제거합니다.")
    @app_commands.describe(
        카드이름="제거할 특수 카드 이름 (자동완성 지원)",
        비밀="나에게만 결과를 표시할지 여부 (기본값: False, 공개)",
    )
    @app_commands.autocomplete(카드이름=special_cards_autocomplete)
    async def remove_special_card(
        self, interaction: discord.Interaction, 카드이름: str, 비밀: bool = False
    ):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck or not deck.special_cards:
            await interaction.response.send_message(
                "[안내] 보유 중인 특수 카드가 없습니다.", ephemeral=True
            )
            return

        target_name = 카드이름.strip()
        removed_card = deck.get_special_card(target_name)
        if not removed_card:
            await interaction.response.send_message(
                f"[오류] 특수 카드 목록에 '{target_name}' 카드가 없습니다.",
                ephemeral=True,
            )
            return

        removed_display = format_special_card_display(removed_card)
        deck.remove_special_card(target_name)
        deck_manager.save_deck(interaction.user.id)
        logger.info(f"특수 카드 제거: {interaction.user.name} -> {target_name}")

        await interaction.response.send_message(
            f"{interaction.user.mention}님의 특수 카드를 제거했습니다:\n"
            f"{removed_display}\n"
            f"- 남은 특수 카드: {len(deck.special_cards)}장",
            ephemeral=비밀,
        )

    @app_commands.command(name="특수카드정보설정", description="이미 등록된 특수 카드의 코스트나 설명을 수정합니다.")
    @app_commands.describe(
        카드이름="정보를 수정할 특수 카드 이름",
        코스트="새로 지정할 기본 소모 코스트 (음이 아닌 정수, 생략 시 유지)",
        설명="새로 지정할 설명 (생략 시 유지)",
    )
    @app_commands.autocomplete(카드이름=special_cards_autocomplete)
    async def update_special_card_info(
        self,
        interaction: discord.Interaction,
        카드이름: str,
        코스트: int | None = None,
        설명: str | None = None,
    ):
        deck = deck_manager.get_deck(interaction.user.id)
        if not deck or not deck.special_cards:
            await interaction.response.send_message(
                "[안내] 보유 중인 특수 카드가 없습니다.", ephemeral=True
            )
            return

        if 설명 is None and 코스트 is None:
            await interaction.response.send_message(
                "[오류] 수정할 항목(코스트, 설명) 중 최소 하나는 입력해야 합니다.",
                ephemeral=True,
            )
            return

        if 코스트 is not None and 코스트 < 0:
            await interaction.response.send_message(
                "[오류] 코스트는 0 이상의 정수여야 합니다.", ephemeral=True
            )
            return

        updated = deck.update_special_card_info(
            카드이름,
            cost=코스트,
            description=설명,
        )
        if updated:
            deck_manager.save_deck(interaction.user.id)
            card = deck.get_special_card(카드이름)
            card_display = format_special_card_display(card) if card else f"[{카드이름}]"
            await interaction.response.send_message(
                f"{interaction.user.mention}님의 특수 카드 정보가 수정되었습니다:\n{card_display}",
                ephemeral=False,
            )
        else:
            await interaction.response.send_message(
                f"[오류] 특수 카드 목록에 '{카드이름}' 카드가 없습니다.", ephemeral=True
            )


async def setup(bot: commands.Bot) -> None:
    """Cog를 봇에 등록합니다."""
    await bot.add_cog(DeckCog(bot))

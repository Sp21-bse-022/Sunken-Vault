"""Monster and item definitions, plus the spawn tables that scale with depth."""

from dataclasses import dataclass


@dataclass
class MonsterKind:
    key: str
    name: str
    glyph: str
    hp: int
    attack: int
    defense: int
    xp: int
    min_depth: int


MONSTER_KINDS: dict[str, MonsterKind] = {
    kind.key: kind
    for kind in [
        MonsterKind("rat", "giant rat", "r", 4, 2, 0, 3, 1),
        MonsterKind("goblin", "goblin", "g", 9, 4, 1, 7, 1),
        MonsterKind("skeleton", "skeleton", "s", 14, 6, 2, 13, 3),
        MonsterKind("ogre", "ogre", "O", 22, 8, 3, 22, 5),
        MonsterKind("wraith", "wraith", "W", 28, 10, 4, 32, 6),
        MonsterKind("dragon", "cave dragon", "D", 44, 13, 6, 60, 8),
    ]
}


def spawn_table(depth: int) -> list[tuple[str, int]]:
    """Weighted (kind, weight) pairs: shallow monsters fade out as you descend."""
    table: list[tuple[str, int]] = []
    for kind in MONSTER_KINDS.values():
        if depth < kind.min_depth:
            continue
        # Peaks three levels after a monster first appears, then tapers off.
        weight = max(1, 10 - abs(depth - (kind.min_depth + 3)) * 2)
        table.append((kind.key, weight))
    return table


@dataclass
class Monster:
    kind: str
    x: int
    y: int
    hp: int
    awake: bool = False

    @property
    def spec(self) -> MonsterKind:
        return MONSTER_KINDS[self.kind]


@dataclass
class Item:
    kind: str  # "potion" | "gold" | "shard"
    x: int
    y: int
    amount: int = 0


ITEM_GLYPHS = {"potion": "!", "gold": "$", "shard": "*"}


@dataclass
class Player:
    x: int = 0
    y: int = 0
    hp: int = 30
    max_hp: int = 30
    attack: int = 6
    defense: int = 2
    level: int = 1
    xp: int = 0
    gold: int = 0
    potions: int = 3
    kills: int = 0
    has_shard: bool = False

    @property
    def xp_to_next(self) -> int:
        return self.level * 22

    def grant_xp(self, amount: int) -> list[str]:
        self.xp += amount
        messages: list[str] = []
        while self.xp >= self.xp_to_next:
            self.xp -= self.xp_to_next
            self.level += 1
            self.max_hp += 8
            self.hp = self.max_hp
            self.attack += 1
            if self.level % 2 == 0:
                self.defense += 1
            messages.append(f"You feel stronger — level {self.level}!")
        return messages

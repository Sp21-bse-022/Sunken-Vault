"""In-memory game store with a simple LRU cap. Swap for Redis to scale out."""

from collections import OrderedDict

from app.game.engine import Game

MAX_GAMES = 500


class GameStore:
    def __init__(self, max_games: int = MAX_GAMES) -> None:
        self._games: OrderedDict[str, Game] = OrderedDict()
        self._max_games = max_games

    def put(self, game: Game) -> Game:
        self._games[game.id] = game
        self._games.move_to_end(game.id)
        while len(self._games) > self._max_games:
            self._games.popitem(last=False)
        return game

    def get(self, game_id: str) -> Game | None:
        game = self._games.get(game_id)
        if game is not None:
            self._games.move_to_end(game_id)
        return game

    def delete(self, game_id: str) -> bool:
        return self._games.pop(game_id, None) is not None

    def clear(self) -> None:
        self._games.clear()

    def __len__(self) -> int:
        return len(self._games)


store = GameStore()

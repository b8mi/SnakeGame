import json
import os
import random
import select
import shutil
import sys
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import termios
    import tty

RESET = "\033[0m"
DIM = "\033[90m"
WHITE = "\033[97m"
BOLD = "\033[1m"
HEAD = f"{BOLD}{WHITE}% {RESET}"
BODY = f"{WHITE}# {RESET}"
FOOD = f"{BOLD}{WHITE}* {RESET}"
BG = (f"{DIM}▪ {RESET}", f"{DIM}▫ {RESET}")

SCORE_FILE = Path.home() / ".snake_leaderboard.json"

DIRECTIONS = {
    "w": (0, -1),
    "s": (0, 1),
    "a": (-1, 0),
    "d": (1, 0),
    "up": (0, -1),
    "down": (0, 1),
    "left": (-1, 0),
    "right": (1, 0)
}

MOVES = ((0, -1), (0, 1), (-1, 0), (1, 0))

MODES = {
    "1": "PLAY",
    "2": "ZEN",
    "3": "BORDERLESS",
    "4": "ZEN AI"
}

DIFFICULTIES = {
    "1": ("Easy", 0.20),
    "2": ("Normal", 0.13),
    "3": ("Hard", 0.065)
}


def dimensions():
    while True:
        try:
            width = int(input("x (width): "))
            height = int(input("y (height): "))

        except ValueError:
            print("Enter whole numbers.")
            continue

        if min(width, height) < 2:
            print("Both dimensions must be at least 2.")
            continue

        return width, height


def choose_mode():
    aliases = {
        "play": "1",
        "p": "1",
        "zen": "2",
        "z": "2",
        "zen mode": "2",
        "borderless": "3",
        "b": "3",
        "borderless mode": "3",
        "wrap": "3",
        "ai": "4",
        "zen ai": "4"
    }

    while True:
        print("\nSNAKE")
        print("1) Play")
        print("2) Zen mode (Hamiltonian)")
        print("3) Borderless mode")
        print("4) Zen mode (Adaptive AI)")
        print("5) Leaderboard")
        print("Q) Quit")

        choice = input("Choose: ").strip().lower()
        choice = aliases.get(choice, choice)

        if choice in MODES:
            return MODES[choice]

        if choice == "5":
            show_leaderboard()

        elif choice in ("q", "quit"):
            return None

        else:
            print("Invalid choice.")


def choose_difficulty():
    print("\n1) Easy")
    print("2) Normal")
    print("3) Hard")

    while True:
        choice = input("Difficulty [2]: ").strip().lower() or "2"

        for key, (name, delay) in DIFFICULTIES.items():
            if choice in (key, name.lower()):
                return name, delay

        print("Invalid difficulty.")


def load_scores():
    try:
        data = json.loads(SCORE_FILE.read_text(encoding="utf-8"))

        if not isinstance(data, list):
            return []

        return [
            row for row in data
            if isinstance(row, dict)
            and isinstance(row.get("score"), int)
            and all(
                isinstance(row.get(key), str)
                for key in ("mode", "difficulty", "board", "name")
            )
        ]

    except (OSError, ValueError):
        return []


def save_score(mode, difficulty, width, height, score):
    if score <= 0:
        return

    name = input("Leaderboard name [Player]: ").strip()[:24] or "Player"
    records = load_scores()
    board = f"{width}x{height}"

    records.append({
        "name": name,
        "mode": mode,
        "difficulty": difficulty,
        "board": board,
        "score": score
    })

    group = sorted(
        (
            row for row in records
            if (row["mode"], row["difficulty"], row["board"])
            == (mode, difficulty, board)
        ),
        key=lambda row: row["score"],
        reverse=True
    )[:10]

    records = [
        row for row in records
        if (row["mode"], row["difficulty"], row["board"])
        != (mode, difficulty, board)
    ] + group

    temporary = SCORE_FILE.with_suffix(".tmp")

    try:
        temporary.write_text(json.dumps(records, indent=2), encoding="utf-8")
        temporary.replace(SCORE_FILE)

    except OSError as error:
        print(f"Could not save score: {error}")


def show_leaderboard():
    records = load_scores()

    if not records:
        print("No scores recorded yet.")
        return

    groups = sorted({
        (row["mode"], row["difficulty"], row["board"])
        for row in records
    })

    for mode, difficulty, board in groups:
        print(f"\n{mode} | {difficulty} | {board}")

        scores = sorted(
            (
                row for row in records
                if (row["mode"], row["difficulty"], row["board"])
                == (mode, difficulty, board)
            ),
            key=lambda row: row["score"],
            reverse=True
        )

        for index, row in enumerate(scores[:10], 1):
            print(f"{index:>2}. {row['name']:<24} {row['score']}")


def zen_cycle(width, height):
    if width % 2:
        if height % 2 == 0:
            return [(y, x) for x, y in zen_cycle(height, width)]

        width -= 1

    path = [(0, y) for y in range(height)]

    for x in range(1, width):
        if x % 2:
            ys = range(height - 1, 0, -1)

        else:
            ys = range(1, height)

        path.extend((x, y) for y in ys)

    path.extend((x, 0) for x in range(width - 1, 0, -1))

    return path


def spawn_food(width, height, snake, allowed=None):
    occupied = set(snake)

    if allowed is not None:
        candidates = allowed

    else:
        candidates = (
            (x, y)
            for y in range(height)
            for x in range(width)
        )

    free = [point for point in candidates if point not in occupied]

    return random.choice(free) if free else None


def inside_board(point, width, height):
    x, y = point

    return 0 <= x < width and 0 <= y < height


def next_position(head, direction, width, height, borderless=False):
    target = (head[0] + direction[0], head[1] + direction[1])

    if borderless:
        return target[0] % width, target[1] % height

    return target if inside_board(target, width, height) else None


def body_collision(snake, target, growing):
    occupied = set(snake)

    if not growing:
        occupied.discard(snake[-1])

    return target in occupied


def change_direction(direction, key, snake):
    proposed = DIRECTIONS.get(key)

    if proposed is None:
        return direction

    if len(snake) > 1 and proposed == (-direction[0], -direction[1]):
        return direction

    return proposed


def neighbors(point, width, height):
    for move in MOVES:
        target = next_position(point, move, width, height)

        if target is not None:
            yield target


def distances(start, blocked, width, height):
    queue = deque([start])
    distance = {start: 0}

    while queue:
        point = queue.popleft()

        for target in neighbors(point, width, height):
            if target not in blocked and target not in distance:
                distance[target] = distance[point] + 1
                queue.append(target)

    return distance


def adaptive_move(snake, food, width, height):
    candidates = []

    for target in neighbors(snake[0], width, height):
        growing = target == food

        if body_collision(snake, target, growing):
            continue

        simulated = deque(snake)
        simulated.appendleft(target)

        if not growing:
            simulated.pop()

        if len(simulated) == width * height:
            return target

        blocked = set(simulated)
        blocked.discard(target)
        blocked.discard(simulated[-1])

        reachable = distances(target, blocked, width, height)

        tail_safe = simulated[-1] in reachable
        food_distance = reachable.get(food, width * height + 1)
        space = len(reachable)

        enough_space = space >= min(
            len(simulated),
            width * height - len(simulated) + 2
        )

        rank = (
            tail_safe,
            enough_space,
            growing,
            -food_distance,
            space
        )

        candidates.append((rank, target))

    return max(candidates)[1] if candidates else None


def display(width, height, snake, food, score, mode, difficulty, undos):
    head = snake[0]
    body = set(snake)
    body.discard(head)

    output = [
        "\033[H",
        f"{mode} | {difficulty} | score: {score} | U: undo ({undos}) | Q: quit\n"
    ]

    for y in range(height):
        row = []

        for x in range(width):
            point = (x, y)

            if point == head:
                row.append(HEAD)

            elif point in body:
                row.append(BODY)

            elif point == food:
                row.append(FOOD)

            else:
                row.append(BG[(x + y) % 2])

        output.append("".join(row) + "\n")

    output.append("\033[J")

    sys.stdout.write("".join(output))
    sys.stdout.flush()


@contextmanager
def raw_keyboard():
    if os.name != "nt" and sys.stdin.isatty():
        fd = sys.stdin.fileno()
        previous = termios.tcgetattr(fd)
        tty.setcbreak(fd)

        try:
            yield

        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, previous)

    else:
        yield


def get_key():
    if os.name == "nt":
        key = None

        while msvcrt.kbhit():
            char = msvcrt.getwch()

            if char in ("\x00", "\xe0"):
                arrows = {
                    "H": "up",
                    "P": "down",
                    "K": "left",
                    "M": "right"
                }

                key = arrows.get(msvcrt.getwch(), key)

            else:
                char = char.lower()

                if char in ("q", "u"):
                    return char

                if char in DIRECTIONS:
                    key = char

        return key

    if not sys.stdin.isatty():
        return None

    fd = sys.stdin.fileno()

    if not select.select([fd], [], [], 0)[0]:
        return None

    data = os.read(fd, 64).decode(errors="ignore")

    arrows = {
        "\x1b[A": "up",
        "\x1b[B": "down",
        "\x1b[D": "left",
        "\x1b[C": "right"
    }

    key = None
    index = 0

    while index < len(data):
        sequence = data[index:index + 3]

        if sequence in arrows:
            key = arrows[sequence]
            index += 3
            continue

        char = data[index].lower()

        if char in ("q", "u"):
            return char

        if char in DIRECTIONS:
            key = char

        index += 1

    return key


def run(width, height, mode, difficulty, delay):
    zen = mode == "ZEN"
    adaptive = mode == "ZEN AI"
    borderless = mode == "BORDERLESS"

    path = zen_cycle(width, height) if zen else None
    next_index = 1 if zen else 0
    direction = (1, 0)

    snake = deque([
        path[0] if zen else (width // 2, height // 2)
    ])

    food = spawn_food(width, height, snake, path)

    score = 0
    won = False
    quit_game = False
    reason = ""

    history = deque(maxlen=100)
    used_undo = False

    sys.stdout.write("\033[2J\033[?25l")
    sys.stdout.flush()

    try:
        with raw_keyboard():
            while True:
                display(
                    width, height, snake, food,
                    score, mode, difficulty, len(history)
                )

                time.sleep(delay)

                key = get_key()

                if key == "q":
                    quit_game = True
                    break

                if key == "u":
                    if history:
                        snake, food, score, direction, next_index, rng = history.pop()
                        random.setstate(rng)
                        used_undo = True

                    continue

                snapshot = (
                    deque(snake),
                    food,
                    score,
                    direction,
                    next_index,
                    random.getstate()
                )

                if zen:
                    target = path[next_index]
                    next_index = (next_index + 1) % len(path)

                elif adaptive:
                    target = adaptive_move(snake, food, width, height)

                else:
                    direction = change_direction(direction, key, snake)

                    target = next_position(
                        snake[0], direction, width,
                        height, borderless
                    )

                growing = target == food

                if target is None or body_collision(snake, target, growing):
                    if adaptive:
                        reason = "No legal move."

                    elif target is None:
                        reason = "You hit a wall."

                    else:
                        reason = "You hit your own body."

                    if history:
                        print(f"{reason} U: undo | Q: end game", flush=True)

                        while True:
                            time.sleep(0.05)
                            recovery = get_key()

                            if recovery == "q" or not sys.stdin.isatty():
                                break

                            if recovery == "u":
                                snake, food, score, direction, next_index, rng = history.pop()

                                random.setstate(rng)
                                used_undo = True
                                break

                        if recovery == "u":
                            continue

                    break

                history.append(snapshot)
                snake.appendleft(target)

                if growing:
                    score += 1

                    food = spawn_food(width, height, snake, path)

                    if food is None:
                        won = True

                        display(
                            width, height, snake, food,
                            score, mode, difficulty, len(history)
                        )

                        break

                else:
                    snake.pop()

    except KeyboardInterrupt:
        quit_game = True

    finally:
        sys.stdout.write("\033[?25h\033[0m\n")
        sys.stdout.flush()

    if won:
        print(f"YOU WIN! Score: {score}")

    elif quit_game:
        print(f"Game ended. Score: {score}")

    else:
        print(f"Game over! Score: {score}\n{reason}")

    if used_undo:
        print("Practice run: scores with undo are not ranked.")

    elif not zen and not adaptive:
        save_score(mode, difficulty, width, height, score)


def check_terminal(width, height):
    columns, lines = shutil.get_terminal_size((80, 24))

    required_columns = max(width * 2, 75)
    required_lines = height + 3

    if columns < required_columns or lines < required_lines:
        print(f"Tip: enlarge your terminal to at least {required_columns} columns × {required_lines} lines.")
        input("Press Enter to start...")


def main():
    if os.name == "nt":
        os.system("")

    if not sys.stdin.isatty():
        print("Run this game in an interactive terminal.")
        return

    try:
        while True:
            mode = choose_mode()

            if mode is None:
                return

            width, height = dimensions()
            difficulty, delay = choose_difficulty()

            check_terminal(width, height)

            if mode == "ZEN" and width % 2 and height % 2:
                print("Both dimensions are odd. Hamiltonian mode leaves one column unused.")
                input("Press Enter to start...")

            elif mode == "BORDERLESS":
                print("Cross any edge to appear on the opposite side.")
                print("Body collisions still count.")
                input("Press Enter to start...")

            run(width, height, mode, difficulty, delay)

    except (KeyboardInterrupt, EOFError):
        print("\nGoodbye!")


if __name__ == "__main__":
    main()

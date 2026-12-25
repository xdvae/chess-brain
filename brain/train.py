"""The teacher. Shows the network positions, lets it guess Stockfish's move, and corrects every weight."""
import copy, math, os, time
import numpy as np
import torch
import torch.nn.functional as F
from . import store
from .encode import SIZE
from .net import Net, best_device, load_brain, planes, save_brain, targets

HELD_BACK = 20_000  # positions kept out of training, to test it on things it has never seen


class Library:
    """All training positions, in memory. New files are picked up while training runs."""

    def __init__(self, room, folder, pattern):
        self.a = np.empty((room, SIZE), np.uint8)
        self.n, self.folder, self.pattern, self.seen = 0, folder, pattern, set()

    def refresh(self):
        for f in sorted(self.folder.glob(self.pattern)):
            if f.name in self.seen:
                continue
            x = np.load(f)
            x = x[:max(0, len(self.a) - self.n)]
            self.a[self.n:self.n + len(x)] = x
            self.n += len(x)
            self.seen.add(f.name)

    def sample(self, rng, k):
        return self.a[rng.integers(0, self.n, k)]


class Lessons(Library):
    """A pile that keeps being refilled. When it is full, the oldest go first."""

    def refresh(self):
        for f in sorted(self.folder.glob(self.pattern)):
            if f.name in self.seen:
                continue
            try:
                x = np.load(f)
            except (OSError, ValueError):  # just being cleaned up
                continue
            self.a[np.arange(self.n, self.n + len(x)) % len(self.a)] = x
            self.n += len(x)
            self.seen.add(f.name)

    def sample(self, rng, k):
        return self.a[rng.integers(0, min(self.n, len(self.a)), k)]


def main():
    cfg = store.settings()
    device = best_device()
    cuda = device == "cuda"
    torch.backends.cudnn.benchmark = True
    if not cuda:
        torch.set_num_threads(max(1, (os.cpu_count() or 2) - 1))
    status = store.RUN / "train.json"
    say = lambda note: store.write_json(status, {**(store.read_json(status) or {}), "note": note, "speed": 0})

    # ---- wake up the network, or make a new one full of random numbers
    net = Net(cfg["channels"], cfg["blocks"]).to(device, memory_format=torch.channels_last)
    decay = [p for p in net.parameters() if p.ndim > 1]
    plain = [p for p in net.parameters() if p.ndim <= 1]
    opt = torch.optim.AdamW([{"params": decay, "weight_decay": 0.02}, {"params": plain, "weight_decay": 0}],
                            lr=cfg["learning_rate"], fused=cuda)
    smooth = copy.deepcopy(net).eval()  # a running average of the weights: plays better than the raw ones
    for p in smooth.parameters():
        p.requires_grad_(False)
    step, seen, seconds = 0, 0, 0.0
    ck = store.RUN / "train.pt"
    if ck.exists():
        d = torch.load(ck, map_location=device, weights_only=True)
        if tuple(d["shape"]) != net.shape:
            raise RuntimeError("settings.json asks for a different brain size than the saved one. "
                               "Move the 'run' folder away to start a new brain, or put the old size back.")
        net.load_state_dict(d["net"]); smooth.load_state_dict(d["smooth"]); opt.load_state_dict(d["opt"])
        step, seen, seconds = d["step"], d["seen"], d["seconds"]

    books = Library(int(cfg["positions_millions"] * 1e6) + 1_000_000, store.DATA, "shard_*.npy")
    lessons = Lessons(500_000, store.LESSONS, "lesson_*.npy")
    made = Lessons(3_000_000, store.MADE, "made_*.npy")
    books.refresh()
    if books.n == 0:
        say("Waiting for the first positions to arrive")
    while books.n == 0:
        if store.stopping():
            return
        time.sleep(1)
        books.refresh()
    lessons.refresh()
    made.refresh()
    held = min(HELD_BACK, books.n // 10)
    test = torch.from_numpy(books.a[:held].copy()).to(device)
    # move the test positions out of reach of training
    books.a[:held] = books.a[books.n - held:books.n]

    rng = np.random.default_rng(step + 1)
    batch = cfg["batch"]
    use_bf16 = cuda and torch.cuda.is_bf16_supported()
    scaler = torch.amp.GradScaler("cuda", enabled=cuda and not use_bf16)
    cast = lambda: torch.autocast(device, dtype=torch.bfloat16 if use_bf16 else torch.float16, enabled=cuda)
    # snapshots at 1x, 2x, 5x... so you can play its younger selves
    marks = [int(m * 10 ** e) for e in range(4, 11) for m in (1, 2, 5)]
    done_marks = {p.stem for p in store.SNAPS.glob("*.pt")}

    def save_all():
        tmp = ck.with_name("train.pt.tmp")
        torch.save({"shape": net.shape, "net": net.state_dict(), "smooth": smooth.state_dict(), "opt": opt.state_dict(),
                    "step": step, "seen": seen, "seconds": seconds}, tmp)
        store.replace(tmp, ck)
        save_latest()

    def save_latest():
        save_brain(smooth, store.RUN / "latest.pt", seen=seen, hours=seconds / 3600)

    @torch.inference_mode()
    def check():
        right = top3 = n = 0
        gap = 0.0
        for i in range(0, len(test), 2048):
            r = test[i:i + 2048]
            with cast():
                p, v = smooth(planes(r))
            m, w = targets(r)
            t = p.float().topk(3, 1).indices
            right += (t[:, 0] == m).sum().item()
            top3 += (t == m[:, None]).any(1).sum().item()
            gap += (torch.sigmoid(v.float()) - w).abs().sum().item()
            n += len(r)
        return {"match": right / n, "top3": top3 / n, "gap": gap / n}

    if not (store.RUN / "latest.pt").exists():
        save_latest()
    store.write_json(status, {"device": torch.cuda.get_device_name(0) if cuda else "processor only (no NVIDIA card found)",
                              "seen": seen, "seconds": seconds, "speed": 0, **check(), "params": sum(p.numel() for p in net.parameters())})
    last = tick = time.time()
    last_save = last_full = last_check = last
    since = 0
    loss_sum = torch.zeros((), device=device)
    loss_n = 0
    checked = {}
    ctl = store.control()
    rollback = store.RUN / "rollback.json"
    try:
        while True:
            began = time.time()
            # learning rate: warm up, then glide down over the planned hours
            glide = min(1.0, seconds / (cfg["hours"] * 3600))
            lr = cfg["learning_rate"] * min(1, (step + 1) / 500) * (0.02 + 0.98 * 0.5 * (1 + math.cos(math.pi * glide)))
            for g in opt.param_groups:
                g["lr"] = lr
            # up to a tenth of every batch is its own mistakes
            k = int(batch * 0.1 * min(1, lessons.n / 100_000))
            # and up to a quarter is brand new positions that exist nowhere else
            m = int(batch * 0.25 * min(1, made.n / 1_000_000))
            rec = np.concatenate([p.sample(rng, c) for p, c in ((books, batch - k - m), (lessons, k), (made, m)) if c])
            rec = torch.from_numpy(rec).to(device, non_blocking=True)
            move, win = targets(rec)
            net.train()
            with cast():
                p, v = net(planes(rec).contiguous(memory_format=torch.channels_last))
            loss = F.cross_entropy(p.float(), move) + F.binary_cross_entropy_with_logits(v.float(), win)
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(net.parameters(), 2.0)
            scaler.step(opt)
            scaler.update()
            step += 1
            seen += batch
            since += batch
            loss_sum += loss.detach()
            loss_n += 1
            with torch.no_grad():
                keep = min(0.999, step / (step + 20))
                torch._foreach_lerp_(list(smooth.parameters()), list(net.parameters()), 1 - keep)
                for a, b in zip(smooth.buffers(), net.buffers()):
                    a.lerp_(b, 1 - keep) if a.is_floating_point() else a.copy_(b)

            now = time.time()
            if ctl["effort"] < 100:  # leave the laptop some air
                if cuda:
                    torch.cuda.synchronize()
                time.sleep((time.time() - began) * (100 / ctl["effort"] - 1))
                now = time.time()
            seconds += min(now - last, 30)
            last = now
            if marks and seen >= marks[0]:
                while marks and seen >= marks[0]:
                    mark = marks.pop(0)
                if f"{mark:012d}" not in done_marks:
                    save_brain(smooth, store.SNAPS / f"{mark:012d}.pt", seen=seen, hours=seconds / 3600)
            if now - tick >= 2:
                if now - last_check > 60 or not checked:
                    checked = check()
                    last_check = now
                    store.append_line(store.RUN / "progress.jsonl", {"h": seconds / 3600, "seen": seen, "match": checked["match"], "gap": checked["gap"]})
                store.write_json(status, {
                    "device": torch.cuda.get_device_name(0) if cuda else "processor only (no NVIDIA card found)",
                    "seen": seen, "seconds": seconds, "speed": since / (now - tick), "loss": loss_sum.item() / loss_n,
                    "lr": lr, "lessons": lessons.n, "made": made.n, "books": books.n, "planned": cfg["hours"], **checked,
                    "params": sum(p.numel() for p in net.parameters())})
                books.refresh()
                lessons.refresh()
                made.refresh()
                loss_sum.zero_()
                since = loss_n = 0
                ctl = store.control()
                if rollback.exists():  # lost the duel badly: carry on from the champion instead
                    champ, _ = load_brain(store.RUN / "champion.pt", device)
                    net.load_state_dict(champ.state_dict())
                    smooth.load_state_dict(champ.state_dict())
                    opt.state.clear()
                    rollback.unlink(missing_ok=True)
                if now - last_save > 120:
                    save_latest()
                    last_save = now
                if now - last_full > 600:
                    save_all()
                    last_full = now
                if store.resting():
                    save_all()
                    say("Paused")
                    store.wait_while_paused()
                    ctl = store.control()
                if store.stopping():
                    return
                tick = last = time.time()
    finally:
        save_all()

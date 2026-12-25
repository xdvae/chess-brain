"""The brain: a residual convolutional network with two answers.

  policy: how much it likes every possible from-square -> to-square move (64 x 64 numbers)
  value:  how likely the side to move is to win
"""
import torch
import torch.nn as nn
import torch.nn.functional as F
from . import store

PLANES = 17  # 6 of my piece types, 6 of theirs, 4 castling rights, 1 en passant


def planes(rec):
    """37-byte records (uint8 tensor, on any device) -> what the network sees, N x 17 x 8 x 8."""
    b = rec[:, :32]
    sq = torch.stack((b & 15, b >> 4), 2).reshape(-1, 64).long()
    x = torch.zeros(len(rec), PLANES, 64, device=rec.device)
    pieces = F.one_hot(sq, 13)[:, :, 1:].permute(0, 2, 1)
    x[:, :12] = pieces
    meta = rec[:, 32].long()
    for i in range(4):
        x[:, 12 + i] = ((meta >> i) & 1).float()[:, None]
    ep = meta >> 4
    files = torch.arange(64, device=rec.device) % 8 + 1
    x[:, 16] = (ep[:, None] == files).float()
    return x.reshape(-1, PLANES, 8, 8)


def targets(rec):
    r = rec.long()
    return r[:, 33] + (r[:, 34] << 8), (r[:, 35] + (r[:, 36] << 8)).float() / 65535


class Block(nn.Module):
    def __init__(self, c):
        super().__init__()
        self.a = nn.Conv2d(c, c, 3, padding=1, bias=False)
        self.na = nn.BatchNorm2d(c)
        self.b = nn.Conv2d(c, c, 3, padding=1, bias=False)
        self.nb = nn.BatchNorm2d(c)
        self.squeeze = nn.Linear(c, c // 4)   # looks at the whole board at once...
        self.excite = nn.Linear(c // 4, c)    # ...and turns channels up or down
        nn.init.zeros_(self.nb.weight)

    def forward(self, x):
        y = F.relu(self.na(self.a(x)))
        y = self.nb(self.b(y))
        s = torch.sigmoid(self.excite(F.relu(self.squeeze(y.mean((2, 3))))))
        return F.relu(x + y * s[:, :, None, None])


class Net(nn.Module):
    def __init__(self, channels=128, blocks=10):
        super().__init__()
        self.shape = (channels, blocks)
        self.stem = nn.Sequential(nn.Conv2d(PLANES, channels, 3, padding=1, bias=False), nn.BatchNorm2d(channels), nn.ReLU())
        self.body = nn.Sequential(*[Block(channels) for _ in range(blocks)])
        self.d = 64
        self.source = nn.Conv2d(channels, self.d, 1)  # which piece wants to move
        self.dest = nn.Conv2d(channels, self.d, 1)    # where it wants to go
        self.vconv = nn.Conv2d(channels, 16, 1)
        self.vhead = nn.Sequential(nn.Linear(16 * 64, 128), nn.ReLU(), nn.Linear(128, 1))

    def forward(self, x, peek=False):
        h = self.body(self.stem(x))
        a = self.source(h).flatten(2).transpose(1, 2)
        b = self.dest(h).flatten(2)
        policy = (a @ b).flatten(1) / self.d ** 0.5
        value = self.vhead(F.relu(self.vconv(h)).flatten(1))[:, 0]
        return (policy, value, h) if peek else (policy, value)


def best_device():
    return "cuda" if torch.cuda.is_available() else "cpu"


def save_brain(net, path, **info):
    tmp = path.with_name(path.name + ".tmp")
    state = {k: v.half().cpu() if v.is_floating_point() else v.cpu() for k, v in net.state_dict().items()}
    torch.save({"shape": net.shape, "state": state, "info": info}, tmp)
    store.replace(tmp, path)


def load_brain(path, device=None):
    d = torch.load(path, map_location="cpu", weights_only=True)
    net = Net(*d["shape"])
    net.load_state_dict({k: v.float() if v.is_floating_point() else v for k, v in d["state"].items()})
    net.to(device or best_device()).eval()
    return net, d["info"]

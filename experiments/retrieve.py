"""Retrieve three catalogue cards for each turn without seeing any targets."""
import argparse
from collections import defaultdict
from pathlib import Path
import re

from catalogue import HERE, card, encode, load, records
from backend.hybrid_index import Encoder, Sparse, np
from advanced.models import pairs


def views():
    for row in records():
        c = card(row)
        lead = " ".join([c["number"], c["title"], c["type"], c["date"], c["medium"], *c["shows"]])
        yield dict(id=c["number"], lead=lead, body=c["description"] + " " + c["did_you_know"])


def top(scores, count):
    return sorted(scores, key=lambda k: (-scores[k], k))[:count]


def unique(values):
    return list(dict.fromkeys(values))


class Search:
    def __init__(self):
        self.encoder = Encoder()
        self.reranker = pairs("rank")
        docs = list(views())
        self.bm25 = Sparse(docs)
        self.text = {d["id"]: d["lead"] + " " + d["body"] for d in docs}
        batches = sorted(((d["id"], tokens) for d in docs for tokens in self.encoder.passages(d)),
                         key=lambda pair: len(pair[1]))
        self.numbers = [number for number, _ in batches]
        self.matrix = np.vstack([self.encoder.batch([tokens for _, tokens in batches[k:k + 12]])
                                 for k in range(0, len(batches), 12)])

    def ranks(self, question):
        scores = np.einsum("ij,j->i", self.matrix, self.encoder.query(question), optimize=False)
        if not np.isfinite(scores).all() or np.max(np.abs(scores)) > 1.0001:
            raise ArithmeticError("invalid cosine similarities")
        dense = defaultdict(lambda: -float("inf"))
        for number, score in zip(self.numbers, scores):
            dense[number] = max(dense[number], float(score))
        semantic = top(dense, 64)
        lexical = top(self.bm25.scores(question), 64)
        fused = defaultdict(float)
        for ranking in (semantic, lexical):
            for rank, number in enumerate(ranking, 1):
                fused[number] += 1 / (60 + rank)
        shortlist = top(fused, 12)
        cross = self.reranker.predict([(question, self.text[k]) for k in shortlist])
        ranked = top(dict(zip(shortlist, cross)), 12)
        explicit = [k for k in re.findall(r"(?<!\d)\d{4}\.\d+(?!\d)", question) if k in self.text]
        # Save both controls for a retrieval-only sensitivity check on identifier handling.
        return dict(dense=semantic[:3], dense_exact=unique(explicit + semantic)[:3],
                    reranked=ranked[:3], hybrid=unique(explicit + ranked)[:3])


def run(folder):
    search = Search()
    for split in ("pilot", "test"):
        result = {}
        for item in load(HERE / f"{split}-questions.json"):
            questions = item["turns"]
            result[item["id"]] = [search.ranks("\n".join(questions[:t + 1])) for t in range(len(questions))]
        data = encode(result)
        if folder:
            (folder / f"{split}-ranks.json").write_bytes(data)
        elif (HERE / f"{split}-ranks.json").read_bytes() != data:
            raise ValueError(f"{split} retrieval differs from the archived rankings")
        print(split, len(result), "dialogues", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write new rankings in a separate directory")
    args = parser.parse_args()
    if args.output and args.output.resolve() == HERE:
        parser.error("keep frozen rankings intact")
    run(args.output)

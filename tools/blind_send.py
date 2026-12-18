"""Send a sealed set of anonymous questions once. No answer sidecar is loaded."""

import base64
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from lab.config import configure, credential
from lab.core import checked, dump, loads, require, sha

from .blind_crops import ROOT, prompt


def main(pin):
    questions = loads(checked(ROOT / "requests.json", pin))
    require(len(questions) == 103, "question count")
    e = configure("magpie_qwen4")
    token = credential(e)
    require(
        token
        and e["url"] == "http://127.0.0.1:3425/v1/chat/completions"
        and e["params"]["model"] == "syncotech-flash/Qwen/Qwen4-35B-A3B",
        "wrong route",
    )
    out = ROOT / "votes"
    out.mkdir(exist_ok=True)

    def send(i):
        q = questions[i]
        require(set(q) == {"image", "options", "question"}, "unexpected field")
        png = checked(ROOT / (q["image"] + ".png"), q["image"])
        text = prompt(q["question"], q["options"])
        content = [
            dict(
                type="image_url",
                image_url=dict(url="data:image/png;base64," + base64.b64encode(png).decode()),
            ),
            dict(type="text", text=text),
        ]
        body = dict(
            model=e["params"]["model"],
            temperature=0,
            max_tokens=2048,
            messages=[dict(role="user", content=content)],
        )
        try:
            with (out / f"{i}.sent").open("x") as f:
                f.write(sha(dump(body)))
        except FileExistsError:
            return
        start = time.monotonic()
        try:
            r = httpx.post(
                e["url"],
                headers={"Authorization": "Bearer " + token},
                json=body,
                timeout=150,
                trust_env=False,
            )
            result = dict(status=r.status_code, response=r.json() if r.status_code == 200 else None)
        except (httpx.HTTPError, ValueError) as exc:
            result = dict(status=type(exc).__name__)
        result.update(elapsed=time.monotonic() - start, question=sha(dump(q)))
        with (out / f"{i}.json").open("xb") as f:
            f.write(dump(result))
        print(i, result["status"], flush=True)

    send(0)
    if loads((out / "0.json").read_bytes())["status"] != 200:
        raise RuntimeError("first call unavailable")
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(send, range(1, len(questions))))


if __name__ == "__main__":
    main(sys.argv[1])

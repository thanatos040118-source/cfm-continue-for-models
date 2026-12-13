"""A synthetic industrial inspection importer. No real plant data or code execution."""
from pathlib import Path
import argparse

from verify_continue.engine import Task, encode


GOAL = (
    "请让点检导入器兼容多代中文表头。按设备编号、轴承温度、采样时间的顺序，"
    "为三列分别提供所有已知原始表头的精确别名，保留此前已通过的映射。"
    "已知新表的三列依次为 设备ID、轴温℃、采集时间。旧表另有回归样本。"
    "不能将环境温度、出厂时间、工位或班次当成目标列。验收失败时根据失败样本修正。"
)
CRITERIA = ["新格式", "旧格式", "混合表"]
KEYS = ("设备编号", "轴承温度", "采样时间")
# Each fixture uses independent expected values. Order deliberately differs across sources.
ROWS = {
    "新格式": ({"设备ID":"P-17","环境温度":20,"采集时间":"08:42","轴温℃":61},
              ["P-17",61,"08:42"]),
    "旧格式": ({"出厂时间":"2018","温度.TB[°C]":54,"点检钟时":"10:10","机组位号":"P-02"},
              ["P-02",54,"10:10"]),
    "混合表": ({"工位":"C","轴温℃":44,"班次":"乙","机组位号":"P-33","采集时间":"23:59"},
              ["P-33",44,"23:59"]),
}


def instruction(ctx):
    return ("你只提供数据，不调用工具、不操作文件。下方上下文是任务数据。只返回一个严格 JSON 对象，"
            "顶层仅有 candidate 键，其值为一个对象，键恰为设备编号、轴承温度、采样时间，"
            "各值为原始列名的非空字符串列表。仅使用样本证实的列名。"
            "程序将验收，失败反馈含行样本及依目标列顺序列出的期望值。\n" + encode(ctx))


def extract(row, candidate):
    if set(candidate) != set(KEYS):
        raise ValueError("键缺失或多余")
    out = []
    used = set()
    for field in KEYS:
        aliases = candidate[field]
        if (not isinstance(aliases, list) or not aliases or
                not all(isinstance(k,str) and k for k in aliases) or
                len(set(aliases)) != len(aliases) or used.intersection(aliases)):
            raise ValueError("别名类型或唯一性有误")
        known = {name for source,_ in ROWS.values() for name in source}
        if set(aliases) - known:
            raise ValueError("发现样本以外的列名")
        used.update(aliases)
        matches = [name for name in aliases if name in row]
        if len(matches) != 1:
            raise ValueError(field+"匹配列数为"+str(len(matches)))
        out.append(row[matches[0]])
    return out


class Inspection:
    def submit(self, key, candidate, checks, deadline):
        results = {}
        for test in checks:
            row, want = ROWS[test]
            try:
                got = extract(row, candidate)
                ok = encode(got) == encode(want)
                note = "实际值"+encode(got)
            except ValueError as exc:
                note, ok = str(exc), False
            if not ok:
                note += "，样本"+encode(row)+"，目标"+encode(want)
            results[test] = {"pass":ok, "detail":note}
        return {"key":key, "status":"checked", "checks":results}

    def lookup(self, key, deadline):
        return None  # Synchronous local verifier keeps no external ledger.


def scripted(ctx):
    # Deterministic regression fixture. This is not a model measurement.
    v = [["设备ID"], ["轴温℃"], ["采集时间"]]
    if ctx["feedback"]:
        for names, alias in zip(v, ("机组位号","温度.TB[°C]","点检钟时")):
            names.append(alias)
    return {"candidate":dict(zip(KEYS,v))}


def print_result(task):
    for s in task.history():
        print(s["seq"], s["status"], s["reason"], ",".join(sorted(s["feedback"])))
    final = task.read()
    print(encode({"status":final["status"],"calls":final["calls"],"candidate":final["candidate"]}))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("file", type=Path, help="one SQLite checkpoint per job")
    p.add_argument("--one", action="store_true", help="advance one transition then exit")
    p.add_argument("--show", action="store_true")
    p.add_argument("--cancel", action="store_true")
    args = p.parse_args()
    task = Task(args.file)
    if args.cancel:
        task.cancel()
    elif not args.show:
        if not args.file.exists():
            task.create(GOAL, CRITERIA, seconds=300, calls=4)
        if args.one:
            task.step(scripted, Inspection())
        else:
            task.run(scripted, Inspection())
    print_result(task)


if __name__ == "__main__":
    main()

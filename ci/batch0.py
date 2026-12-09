#!/usr/bin/env python3
"""验证普通 Spring Boot 项目能否通过 Maven 引入本次构建的 Zeka SSM starter 并运行。

总仓库的 Make 目标和 examples 的 GitHub Actions 工作流共用以下四个操作。

    stage      按总仓库锁定的子仓库提交构建 POM 和 JAR，放入本地候选仓库。
    verify     用两个空 Maven 本地仓库分别解析依赖，比对坐标并核对框架制品摘要。
    smoke      启动 ci/ssm-consumer，发送 HTTP 请求，经 MyBatis 查询 H2 并检查返回值。
    red-green  在临时副本改坏同一条断言并确认它失败，恢复断言后再次运行并确认通过。

在总仓库根目录依次运行 make f01-stage、make f01-verify、make f04-smoke 和
make f04-red-green。四步共用同一个 OUT 目录，默认是 target/batch0。制品来源查
manifest.json，依赖差异查 resolve-a 和 resolve-b，测试失败原因查对应运行的日志和 XML 报告。
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET


CI = Path(__file__).resolve().parent
PRODUCERS = (
    "arco-meta/arco-supreme", "arco-meta/arco-maven-plugin",
    "arco-meta/arco-processor", "arco-meta/arco-builder", "blen-kernel", "cubo-starter",
)
SSM = "cubo-ssm-spring-boot-starter"
TEST = "example.consumer.SsmConsumerSmokeTest"


def git(repo, *args):
    """从 Git 对象库读取基线，不把工作区里的未提交改动带入制品。"""
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def settings(path, candidate=None):
    """候选坐标从文件仓库解析；第三方依赖可复用团队的 Maven 镜像。"""
    root = ET.Element("settings")
    mirror_url = os.environ.get("BATCH0_MIRROR_URL")
    if mirror_url:
        mirror = ET.SubElement(ET.SubElement(root, "mirrors"), "mirror")
        ET.SubElement(mirror, "id").text = "batch0-third-party"
        ET.SubElement(mirror, "mirrorOf").text = "external:*"
        ET.SubElement(mirror, "url").text = mirror_url
    if candidate:
        profile = ET.SubElement(ET.SubElement(root, "profiles"), "profile")
        ET.SubElement(profile, "id").text = "batch0"
        repo = ET.SubElement(ET.SubElement(profile, "repositories"), "repository")
        ET.SubElement(repo, "id").text = "batch0-candidate"
        ET.SubElement(repo, "url").text = candidate.as_uri()
        ET.SubElement(ET.SubElement(root, "activeProfiles"), "activeProfile").text = "batch0"
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def maven(ctx, pom, local, options, log, *, expect_failure=False):
    """每次使用显式的本地仓库和 settings，并保留完整的构建日志。"""
    local.mkdir(parents=True, exist_ok=True)
    command = [str(ctx.root / "mvnw"), "-B", "-ntp", "-s", str(local.parent / "settings.xml"),
               "-Dmaven.repo.local=" + str(local), "-Dstyle.color=never", "-f", str(pom), *options]
    print(f"{log.name}: {pom.parent.name} {' '.join(options[-3:])}", flush=True)
    with log.open("w") as stream:
        result = subprocess.run(command, cwd=ctx.root, stdout=stream, stderr=subprocess.STDOUT)
    if bool(result.returncode) != expect_failure:
        raise SystemExit(f"Unexpected Maven exit {result.returncode}; see {log}")


def stage(ctx):
    """按父 POM、插件、BOM、SSM 的依赖顺序安装，再导出固定版本的 Maven 文件仓库。"""
    if (ctx.out / "manifest.json").exists():
        raise SystemExit(f"Candidate already built. Use a new OUT directory: {ctx.out}")
    builds = ctx.out / "producer"
    builds.mkdir(exist_ok=True)
    producer = Path(tempfile.mkdtemp(prefix="run-", dir=builds))
    settings(producer / "settings.xml")
    source = producer / "source"
    local = producer / "repository"
    revision = git(ctx.root, "rev-parse", "HEAD")
    commits = {}
    for repo in PRODUCERS:
        commit = git(ctx.root, "rev-parse", f"{revision}:{repo}")
        dest = source / repo
        dest.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--quiet", "--local", "--no-checkout",
                        ctx.root / repo, dest], check=True)
        git(dest, "checkout", "--quiet", "--detach", commit)
        commits[repo] = commit
    supreme = ET.parse(source / PRODUCERS[0] / "pom.xml")
    if supreme.findtext("{*}properties/{*}global.version") != ctx.version:
        raise SystemExit("Requested version differs from the pinned framework version")

    steps = [(repo, []) for repo in PRODUCERS[:4]] + [
        ("blen-kernel/blen-kernel-dependencies", ["-N"]), ("blen-kernel", []),
        ("cubo-starter/cubo-boot-dependencies", ["-N"]),
        ("cubo-starter", ["-pl", ":" + SSM, "-am"]),
    ]
    for number, (repo, select) in enumerate(steps, 1):
        maven(ctx, source / repo / "pom.xml", local,
              ["-Dmaven.test.skip=true", "-Djacoco.skip=true", *select, "install"],
              producer / f"{number:02d}-{Path(repo).name}.log")

    # 固定版本消费只需 Maven 标准布局下的 POM、JAR 与校验和。
    # 只导出本地 install 产生的制品，不能把从镜像下载的框架包充当本次产出。
    candidate = ctx.out / "candidate"
    artifacts = {}
    for origin in sorted(local.glob(f"dev/dong4j/*/{ctx.version}/_remote.repositories")):
        installed = [line.split(">=", 1)[0] for line in origin.read_text().splitlines()
                     if line.endswith(">=")]
        for name in installed:
            src = origin.parent / name
            if src.suffix not in {".jar", ".pom"}:
                continue
            relative = src.relative_to(local)
            dest = candidate / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            dest.with_name(name + ".sha1").write_text(hashlib.sha1(src.read_bytes()).hexdigest())
            artifacts[str(relative)] = sha256(src)
    if f"dev/dong4j/{SSM}/{ctx.version}/{SSM}-{ctx.version}.jar" not in artifacts:
        raise SystemExit("Missing locally installed SSM starter")
    info = subprocess.check_output([ctx.root / "mvnw", "-version"], cwd=ctx.root, text=True)
    manifest = {"version": ctx.version, "root_commit": revision, "producer_commits": commits,
                "build_environment": info.strip(), "artifacts": artifacts}
    (ctx.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Staged {len(artifacts)} artifacts in {candidate}")



def resolved_coordinates(ctx, project, run, manifest):
    """比对完整依赖坐标，同时确认每个框架 JAR、父 POM 与 BOM 的来源和摘要。"""
    local = run / "repository"
    tree = run / "tree.json"
    goal = "org.apache.maven.plugins:maven-dependency-plugin:3.8.1:"
    maven(ctx, project / "pom.xml", local, ["-Dzeka.version=" + ctx.version,
          goal + "resolve", goal + "tree", "-DoutputType=json", "-DoutputFile=" + str(tree)],
          run / "resolve.log")
    coordinates = []
    pending = [json.loads(tree.read_text())]
    while pending:
        node = pending.pop()
        pending.extend(node.get("children", []))
        coordinates.append(":".join(str(node.get(key, "")) for key in
                           ("groupId", "artifactId", "type", "classifier", "version", "scope")))
        if node["groupId"] == "dev.dong4j" and node["version"] != ctx.version:
            raise SystemExit(f"Unexpected framework version: {coordinates[-1]}")
    resolved = set()
    for artifact in (local / "dev/dong4j").rglob("*"):
        if artifact.suffix not in {".jar", ".pom"}:
            continue
        rel = str(artifact.relative_to(local))
        origins = (artifact.parent / "_remote.repositories").read_text().splitlines()
        if (artifact.name + ">batch0-candidate=" not in origins
                or manifest["artifacts"].get(rel) != sha256(artifact)):
            raise SystemExit(f"Non-candidate framework artifact: {rel}")
        resolved.add((artifact.parent.parent.name, artifact.suffix))
    required = {("arco-supreme", ".pom"), ("cubo-boot-dependencies", ".pom"),
                ("blen-kernel-dependencies", ".pom"), (SSM, ".jar")}
    if not required <= resolved:
        raise SystemExit(f"Missing framework artifacts: {required - resolved}")
    return "\n".join(sorted(coordinates)) + "\n"


def smoke(ctx, project, run, label, *, red=False):
    """区分断言失败、未执行和环境错误，防止故意红灯的验收误吞真实构建故障。"""
    maven(ctx, project / "pom.xml", run / "repository",
          ["-Dzeka.version=" + ctx.version, "-Dmaven.test.skip=false", "-DskipTests=false",
           "-Dmaven.test.failure.ignore=false", "-DfailIfNoTests=true", "-Dtest=" + TEST,
           "clean", "test"], run / (label + ".log"), expect_failure=red)
    report = project / "target/surefire-reports" / ("TEST-" + TEST + ".xml")
    suite = ET.parse(report).getroot()
    cases = suite.findall("testcase")
    expected = (1, int(red), 0, 0)
    counts = tuple(int(suite.get(key, "0")) for key in ("tests", "failures", "errors", "skipped"))
    if counts != expected or len(cases) != 1 or cases[0].get("name") != "servesDatabaseProbe":
        raise SystemExit(f"Unexpected Surefire results ({label}): {counts}")
    if red:
        failure = cases[0].find("failure")
        if (failure is None or failure.get("type") != "org.opentest4j.AssertionFailedError"
                or "intentionally-wrong" not in failure.get("message", "")):
            raise SystemExit("The intentionally changed assertion did not cause the failure")
    shutil.copyfile(report, run / (label + ".xml"))


def consume(ctx):
    """每次消费都从空本地仓库启动；故意破坏的断言只存在于临时消费工程。"""
    manifest = json.loads((ctx.out / "manifest.json").read_text())
    if manifest["version"] != ctx.version:
        raise SystemExit("Manifest and requested versions differ")
    runs = ("resolve-a", "resolve-b") if ctx.operation == "verify" else (ctx.operation,)
    results = []
    for name in runs:
        dest = ctx.out / name
        dest.mkdir(exist_ok=True)
        run = Path(tempfile.mkdtemp(prefix="run-", dir=dest))
        settings(run / "settings.xml", ctx.out / "candidate")
        project = run / "ssm-consumer"
        shutil.copytree(CI / "ssm-consumer", project, ignore=shutil.ignore_patterns("target"))
        if ctx.operation == "verify":
            coords = resolved_coordinates(ctx, project, run, manifest)
            (dest / "coordinates.txt").write_text(coords)
            results.append(coords)
        else:
            if ctx.operation == "red-green":
                test = project / "src/test/java/example/consumer/SsmConsumerSmokeTest.java"
                original = test.read_text()
                assertion = 'assertEquals("db-42", response.body())'
                if original.count(assertion) != 1:
                    raise SystemExit("Smoke assertion not found")
                test.write_text(original.replace(assertion, assertion.replace("db-42", "intentionally-wrong")))
                try:
                    smoke(ctx, project, run, "red", red=True)
                finally:
                    test.write_text(original)
            smoke(ctx, project, run, "green")
        print(f"Evidence: {run}", flush=True)
    if ctx.operation == "verify" and results[0] != results[1]:
        raise SystemExit("Dependency coordinates differ across clean repositories")


def main():
    """本地 Make 和 examples CI 使用同一入口，构建与消费使用不同的仓库。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["stage", "verify", "smoke", "red-green"])
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--version")
    ctx = parser.parse_args()
    ctx.root = ctx.root.resolve()
    if not ctx.version:
        parent = ET.parse(ctx.root / PRODUCERS[0] / "pom.xml")
        ctx.version = parent.findtext("{*}properties/{*}global.version")
    ctx.out = ctx.out.resolve()
    ctx.out.mkdir(parents=True, exist_ok=True)
    if ctx.operation == "stage":
        stage(ctx)
    else:
        consume(ctx)


if __name__ == "__main__":
    main()

"""按实际用字重新生成中文标题字子集。

新增文案后如果出现缺字（回退到系统宋体），运行一次即可：

    python scripts/subset-serif.py

依赖 fonttools + brotli，并使用系统里的 NotoSerifSC-VF.ttf。
"""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE = pathlib.Path("C:/Windows/Fonts/NotoSerifSC-VF.ttf")
OUTPUT = ROOT / "public/fonts/gba-serif.woff2"
CHARSET = ROOT / "scripts/serif-charset.txt"

# 预留常用政策与城市用字，避免文案微调时缺字
RESERVE = (
    "青年就业政策求职见习基层毕业职业技能培训受益对象申请期限"
    "粤港澳大湾区人才政策问答平台城市落户补贴申请条件材料流程办理时间窗口创业就业住房社保学历学位认证"
    "居住证通行证跨境口岸合作区前海横琴南沙河套科技创新金融贸易专业服务文旅会展教育医疗产业制造供应链"
    "电子信息家电陶瓷装备生态海岛桥隧高速铁路机场港口码头街道社区人事局人力资源和社会保障局办公厅"
    "人民政府公告通知实施细则暂行规定办法意见规划纲要发展战略研究报告白皮书年度季度月份第一二三四五六七八九十百千万亿元平方米公里人口面积经济总量增长比重超过接近左右约等于"
)


def collect() -> str:
    chars = set()
    for path in (ROOT / "src").rglob("*"):
        if path.suffix in (".ts", ".tsx"):
            chars |= set(path.read_text(encoding="utf-8"))
    keep = {
        char
        for char in chars
        if 0x4E00 <= ord(char) <= 0x9FFF
        or 0x3000 <= ord(char) <= 0x303F
        or 0xFF00 <= ord(char) <= 0xFFEF
        or 32 <= ord(char) <= 126
        or char in "，。、；：？！“”‘’（）《》—…·「」『』"
    }
    keep |= set(RESERVE)
    keep -= {"\n", "\t", "\r"}
    return "".join(sorted(keep))


def main() -> None:
    if not SOURCE.exists():
        sys.exit(f"找不到源字体：{SOURCE}")
    CHARSET.write_text(collect(), encoding="utf-8")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "fontTools.subset",
            str(SOURCE),
            f"--text-file={CHARSET}",
            "--flavor=woff2",
            f"--output-file={OUTPUT}",
            "--layout-features=palt,kern,liga,ccmp,locl",
            "--no-hinting",
        ],
        check=True,
    )
    print(f"已生成 {OUTPUT} （{OUTPUT.stat().st_size // 1024} KB）")


if __name__ == "__main__":
    main()

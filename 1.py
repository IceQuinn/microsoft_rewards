import subprocess
import random
import time
import urllib.parse
import time

edge_path = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

keywords = [
    "Python 教程",
    "STM32 开发",
    "嵌入式 系统",
    "Linux 命令",
    "自动化 测试",
    "RTOS 介绍",
    "C语言 指针",
    "ARM Cortex M",
]

for i in range(20):
    timestamp = time.time()
    #keyword = random.choice(keywords) + str(i) + str(i)
    keyword = random.choice(keywords) + " " + str(i)

    encoded = urllib.parse.quote(keyword)
    url = f"https://www.bing.com/search?q={keyword}&form=TSASDS"

    subprocess.Popen([edge_path, url])

    print(f"第{i+1}次搜索：{keyword}")

    time.sleep(10)

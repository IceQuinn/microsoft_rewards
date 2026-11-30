import os
import json
import subprocess
import random
import time
import urllib.parse

# Edge路径
edge_path = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

# Edge用户数据目录
user = os.getlogin()
edge_user_data = rf"C:\Users\mutou\AppData\Local\Microsoft\Edge\User Data"

# 搜索关键词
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

# 每个用户开始随机搜索前，优先搜索这些固定关键词
priority_keywords = [
    "附近的演唱会",
    "互联网套餐",
    "租车",
    
    "机场停车位",
    "度假村",
    "支票账户",
    "邮轮优惠和目的地",
    "二手车优惠信息",
    "优惠券代码和折扣",
    "流媒体平台",
    "tools tipsand deals on home upgrades",

    "鲜花配送",
    "附近的餐厅",
    "video games",

    "plan your future",
    "保险计划",
    "个人贷款",
    "优惠购物清单商品",

    "手机套餐",

    "航班优惠",
]

# 每个用户搜索次数
search_count = 20


def get_profiles():
    """获取所有Edge Profile"""
    profiles = []
    for d in os.listdir(edge_user_data):
        if d == "Default" or d.startswith("Profile"):
            profiles.append(d)
    profiles.sort()
    return profiles


def get_email(profile):
    """读取Profile里的邮箱"""
    pref_path = os.path.join(edge_user_data, profile, "Preferences")

    if not os.path.exists(pref_path):
        return "未知邮箱"

    try:
        with open(pref_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        if "account_info" in data and len(data["account_info"]) > 0:
            return data["account_info"][0].get("email", "未知邮箱")

    except:
        pass

    return "未知邮箱"


def search_with_profile(profile, email):

    print(f"\n===== 开始用户: {profile} =====")
    print(f"邮箱: {email}")

    for i, keyword in enumerate(priority_keywords, start=1):
        encoded = urllib.parse.quote(keyword)
        url = f"https://www.bing.com/search?q={encoded}&form=TSASDS"

        subprocess.Popen(
            [
                edge_path,
                f"--profile-directory={profile}",
                "--new-tab",
                url
            ],
            creationflags=subprocess.CREATE_NO_WINDOW
        )

        print(f"优先搜索第{i}次: {keyword}")
        time.sleep(random.randint(8, 15))

    for i in range(search_count):

        timestamp = int(time.time())
        keyword = random.choice(keywords) + " " + str(timestamp % 1024)
        encoded = urllib.parse.quote(keyword)

        url = f"https://www.bing.com/search?q={encoded}&form=TSASDS"

        # subprocess.Popen([edge_path, url])

        subprocess.Popen(
            [
                edge_path,
                f"--profile-directory={profile}",
                "--new-tab",
                url
            ],
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        # subprocess.Popen([
        #     edge_path,
        #     f"--profile-directory={profile}",
        #     url
        # ])

        print(f"第{i+1}次搜索: {keyword}")

        sleep_time = random.randint(8, 15)
        time.sleep(sleep_time)


def main():

    profiles = get_profiles()

    print("检测到Edge用户：")
    for p in profiles:
        email = get_email(p)
        print(f"{p} -> {email}")

    for profile in profiles:

        email = get_email(profile)
        search_with_profile(profile, email)

    print("\n全部搜索完成")


if __name__ == "__main__":
    main()

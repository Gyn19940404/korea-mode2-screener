# 韩股模式2：Kiwoom REST API 本地行情接入
2026-12-18。主站原有 KRX/NAVER/NXT 更新流程暂保留；本模块必须先在授权网络实测，不能把未经验证的新数据覆盖 stocks_data.js。

## 安全
- 当前仓库公开。不要上传 App Key / App Secret、token、账户资料或 Kiwoom 原始行情。
- 只调用认证及行情查询接口（不含委托、交易或账户读取接口）。
- Kiwoom 仅允许登记过的公网 IP 认证：本地电脑在登记的家庭网络运行。普通 GitHub-hosted Actions IP 不固定；如需云端自动化，必须先有登记过的固定公网出口，并确认数据使用许可。不要把公开仓库绑定有券商凭据的常驻 self-hosted runner。
- 本地脚本交互输入密钥，输入不显示。也可以通过 KIWOOM_APP_KEY / KIWOOM_APP_SECRET 环境变量提供，禁止写入代码。密钥不写磁盘、不提交 Git。
- .kiwoom-private/ 下的 SQLite 文件只留在个人电脑。未确认授权前不要将从券商取得的行情发布到公共 Pages。

## Windows PowerShell：先验证三只股票
在仓库根目录：
```powershell
py -m pip install requests
py scripts/kiwoom_collect.py --days 20
```
按提示分别输入 App Key 和 App Secret。默认取韩国日期的前一天及以前，输出验证状态、代码、行情日期范围和记录数量，不打印 token、不改正式网页。
如需指定交易日或保存：
```powershell
py scripts/kiwoom_collect.py --date 2026-12-17 --codes 005930 000660 034020 --days 240 --save
py scripts/kiwoom_collect.py --date 2026-12-17 --codes 005930 000660 034020 --days 240 --venue NXT --save
py scripts/kiwoom_collect.py --date 2026-12-17 --codes 005930 000660 034020 --days 240 --venue SOR --save
```
先运行少量股票。全市场（可能耗时数十分钟）仅验证通过后：
```powershell
py scripts/kiwoom_collect.py --all --days 240 --save --venue KRX
```
数据库默认路径 .kiwoom-private/live.sqlite3（模拟投资数据单独保存在 mock.sqlite3）。
主键：代码、交易所、是否仅正규장、是否复权、交易日；保存观察时间。重复下载更新同一主键。每只股票失败会报告，整次返回非零退出码，不冒充完整。
KRX、NXT、SOR分别保存；SOR 是合并口径，不能再叠加 KRX/NXT。
交易额字段原接口单位为百万韩元，已换算为韩元但保留百万韩元精度。不可当作精确到1元的交易额，也不使用收盘价乘成交量替代。不同口径、复权方式不能混入同一历史序列。
接口与字段尚未使用你的真实凭据验证，所以不能保证全市场覆盖、NXT资格、日期完整性或实际成交口径。验证之后再迁移原模式2筛选器；验证时不修改筛选规则。

## 官方文档
- OAuth: https://openapi.kiwoom.com/guide/apiGuideContents/a1/au10001
- 日线: https://openapi.kiwoom.com/guide/apiGuideContents/07/ka10081
- 正规场日线: https://openapi.kiwoom.com/m/guide/apiguide/07/ka11081
- IP登记: https://openapi.kiwoom.com/intro/serviceInfo

## 单元测试（不需要 Key）
```powershell
py -m unittest discover -s scripts -p "test_kiwoom_rest.py"
```

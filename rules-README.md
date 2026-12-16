# Rules

此分支由 GitHub Actions 自动维护，存放编译后的规则集产物。**请勿手动修改。**

## 目录结构

```
├── mihomo/       # 自动构建的 mihomo 规则集 (.mrs)
├── singbox/      # 自动构建的 sing-box 规则集 (.srs)
└── manual/
    ├── mihomo/   # 手工 / 第三方 mihomo 规则集 (.mrs)
    └── singbox/  # 手工 / 第三方 sing-box 规则集 (.srs)
```

## 引用方式

### mihomo

```yaml
rule-providers:
  my-direct:
    type: http
    behavior: domain
    format: mrs
    url: https://raw.githubusercontent.com/xinming7/ruleset-builder/rules/mihomo/custom_direct.mrs
    interval: 86400
    path: ./ruleset/custom_direct.mrs

rules:
  - RULE-SET,my-direct,DIRECT
```

### sing-box

```json
{
  "route": {
    "rule_set": [
      {
        "type": "remote",
        "tag": "custom_direct",
        "format": "binary",
        "url": "https://raw.githubusercontent.com/xinming7/ruleset-builder/rules/singbox/custom_direct.srs",
        "update_interval": "1d"
      }
    ]
  }
}
```

### 手工成品

```text
https://raw.githubusercontent.com/xinming7/ruleset-builder/rules/manual/mihomo/<name>.mrs
https://raw.githubusercontent.com/xinming7/ruleset-builder/rules/manual/singbox/<name>.srs
```

## 更新频率

- 源文件变更时自动编译
- 每周一定时全量重新编译
- `manual/` 由源目录中的手工成品单独同步，不参与自动编译
- 构建所用内核由 main 分支的 `Update Kernel` workflow 每周从上游自动同步（mihomo / sing-box）

## 源码

规则源文件和 workflow 在 [main 分支](https://github.com/xinming7/ruleset-builder)。

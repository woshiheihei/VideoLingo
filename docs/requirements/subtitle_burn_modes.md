# 烧录字幕模式（Subtitle Burn-in Modes）需求草案

## 背景
- 现有流程支持生成两类成品：
  - 字幕演示版视频：output/output_sub.mp4（从原视频+SRT 生成）
  - 配音成品视频：output/output_dub.mp4（原视频+配音音轨+可选字幕）
- 过去仅有“是否烧录字幕”的单一开关，实际业务需要更灵活的控制：只烧录原始、只烧录翻译或双语都烧录。

## 目标（Scope）
- 在不改变用户主流程的前提下，提供 3 种字幕烧录模式：
  - source：仅烧录原始字幕（src.srt）
  - translated：仅烧录翻译字幕（trans.srt 或 dub.srt）
  - both：双语同屏（src.srt + trans.srt）
- 支持“不开启烧录”（none）。
- UI、配置、处理脚本三端一致。

## 非目标（Out of Scope）
- 不涉及字幕样式的高级可视化编辑（颜色、阴影、位置的自定义配置保持现状）。
- 不新增外部接口/回调，仅在现有 Streamlit 界面内配置与执行。

## 术语
- 原始字幕（Source）：output/src.srt
- 翻译字幕（Translation）：output/trans.srt
- 配音对齐字幕（Dub-aligned）：output/dub.srt（由配音时间轴生成，时序与配音一致）

## 用户场景
- 仅看原文学习：选择 source 模式。
- 仅看翻译结果：选择 translated 模式。
- 双语对照学习/审校：选择 both 模式（同屏双语）。
- 不需要内嵌字幕：选择 none。

## 配置与兼容
- 配置键（新增）：subtitle_burn_mode，取值：none | source | translated | both（默认 none）。
- 兼容键（保留）：burn_subtitles（bool）。
  - burn_subtitles=false ⇒ subtitle_burn_mode=none。
  - burn_subtitles=true 且无显式模式 ⇒ 默认 translated。
- 相关实现：
  - 配置文件：[config.yaml](../../config.yaml)
  - 字幕版合成逻辑：[core/_7_sub_into_vid.py](../../core/_7_sub_into_vid.py)
  - 配音版合成逻辑：[core/_12_dub_to_vid.py](../../core/_12_dub_to_vid.py)
  - 侧边栏设置：[core/st_utils/sidebar_setting.py](../../core/st_utils/sidebar_setting.py)

## 模式行为定义
- 输出一：output_sub.mp4（字幕演示版）
  - none：不烧录。生成一帧黑屏占位视频（保持现有兼容行为）。
  - source：仅链路叠加 src.srt。
  - translated：仅链路叠加 trans.srt。
  - both：链式叠加 src.srt 后再叠加 trans.srt（沿用当前上下布局与样式）。
- 输出二：output_dub.mp4（配音成品）
  - none：不烧录字幕。
  - translated：优先使用 dub.srt（与配音时序一致）；若缺失，回退 trans.srt。
  - source：使用 src.srt。
  - both：优先尝试 output/src_trans.srt（上下双语合并版）；如无则尝试 output/trans_src.srt。
    - 说明：该双语合并 SRT 基于字幕阶段原时间轴。若配音阶段时序改变较大，显示可能与配音略有偏差（见“待澄清”）。

## UI 交互
- 侧边栏「Subtitles Settings」：
  - Burn-in Subtitles（开关）
  - Subtitle Burn Mode（下拉）：Original only / Translated only / Both (bilingual)
- 开关与模式保持同步：关=none；开且无选择=translated。

## 输入/输出文件
- 输入：
  - output/src.srt、output/trans.srt（由字幕阶段生成）
  - output/dub.srt（由配音阶段合成生成）
- 输出：
  - output/output_sub.mp4
  - output/output_dub.mp4

## 错误与回退
- 当所需 SRT 缺失：
  - 字幕版：提示缺失文件并停止该步（避免生成不符合预期的视频）。
  - 配音版：translated 模式下若 dub.srt 缺失，则回退到 trans.srt；其它模式缺失则提示并跳过烧录。

## 性能与兼容
- 继续支持 ffmpeg GPU 编码（h264_nvenc）。
- 字体：Linux 默认 NotoSansCJK，Mac 使用 Arial Unicode MS；维持现有策略。

## 验收标准（Acceptance Criteria）
- 配置：切换 subtitle_burn_mode 各值，生成结果与定义一致。
- UI：开关与模式联动正确；未配置翻译文件时的提示准确。
- 输出：
  - source：仅原文行显示且样式正确。
  - translated：仅译文行显示且样式正确。
  - both：上下双语均显示，位置与样式与现有实现一致。
  - none：字幕版产生占位视频；配音版无字幕叠加。
- 回退路径：dub.srt 缺失时，translated 模式成功回退至 trans.srt。

## 待澄清（Open Questions）
1. 配音版“双语（both）”是否需要一个“按配音时间轴对齐的双语 SRT”自动产物？
   - 当前沿用字幕阶段的双语合并文件，若配音阶段节奏被调整，双语显示可能与配音轻微错位。
   - 备选方案：基于 dub.srt 时间轴，自动合并原文/译文生成 dub_src_trans.srt（需要新增逻辑）。
2. 是否需要在 UI 中暴露更多样式参数（字号、阴影、间距、位置）？
3. 双语模式在小分辨率下的可读性是否需要自适应策略（字号或边距缩放）？

## 里程碑与回滚
- 里程碑：该能力已接入配置与 UI，并改造了两处合成脚本。
- 回滚：将 subtitle_burn_mode 置为 none 即可恢复到“仅不烧录/占位视频”的旧行为。

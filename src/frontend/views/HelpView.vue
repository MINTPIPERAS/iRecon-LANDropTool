<script setup lang="ts">
import { IS_LAB } from '../edition'
</script>

<template>
  <div class="page-stack">
    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">发送文件</h2>
      </div>
      <ol class="help-steps">
        <li><span class="step-index">1</span><span><strong>添加文件</strong>：点「添加文件」可单选或多选，点「文件夹」可添加整个目录，两者可以一起添加。</span></li>
        <li><span class="step-index">2</span><span><strong>开始发送</strong>：确认左侧选中的接收电脑正确，点「开始发送」等待进度到 100%。</span></li>
      </ol>
    </section>

    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">接收电脑</h2>
      </div>
      <div class="help-section">
        <p>所有接收电脑都在左侧列表中。点击列表项切换当前电脑，点击 + 添加新的接收电脑，点击 ⚙ 修改 IP、用户名和保存位置。</p>
      </div>
      <div class="help-section">
        <h3>直接导出到 U 盘</h3>
        <p>插入 U 盘后，在「发送文件」顶部切到「导出到 U 盘」，选择一个可移动盘即可复制。导出完成后先点「安全弹出」，再拔出 U 盘。</p>
      </div>
      <div v-if="IS_LAB" class="help-section">
        <h3>从 U 盘导入与清理本机数据</h3>
        <p>切到「从 U 盘导入」后，来源只能选 U 盘内的文件或文件夹，目标固定为 <code>D:\NMS\NeuBin\appdata\sequence\pulseq</code>。下方「本机数据清理」只能删除该目录内的文件，默认进回收站；不会删除 iRecon 的配置、密码或日志。</p>
      </div>
    </section>

    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">常见问题</h2>
      </div>
      <div class="help-section">
        <h3>连不上对方电脑？</h3>
        <ul>
          <li>确认两台电脑连接在同一个网络。</li>
          <li>确认接收电脑已开启远程连接（Windows 的 OpenSSH 服务）。</li>
          <li>确认 IP 地址、用户名和密码填写正确。</li>
          <li>确认接收电脑的防火墙允许 22 端口。</li>
        </ul>
      </div>
      <div class="help-section">
        <h3>第一次连接为什么要验证对方电脑？</h3>
        <p>为了确认对方不是冒充的。点「验证对方电脑身份」后，把显示的指纹和接收电脑上的指纹核对一致，再点「确认验证」。以后会自动验证。</p>
      </div>
    </section>
  </div>
</template>

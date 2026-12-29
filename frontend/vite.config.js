import { defineConfig } from 'vite'
export default defineConfig({server:{host:'127.0.0.1',port:5176,proxy:{'/api':'http://127.0.0.1:8020'}},build:{rollupOptions:{output:{manualChunks:{charts:['echarts/core','echarts/charts','echarts/components','echarts/renderers']}}}}})

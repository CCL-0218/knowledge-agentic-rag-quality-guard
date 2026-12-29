import fs from 'node:fs'
import path from 'node:path'
const {chromium}=await import(process.env.PLAYWRIGHT_MODULE||'playwright')
const root=path.resolve('../artifacts');fs.mkdirSync(root,{recursive:true})
const browser=await chromium.launch({channel:'chrome',headless:true})
const page=await browser.newPage({viewport:{width:1280,height:900}})
const errors=[];page.on('pageerror',e=>errors.push(e.message))
await page.addInitScript(()=>{window.nativeDialogCalls=[];for(const kind of ['prompt','confirm','alert'])window[kind]=()=>{window.nativeDialogCalls.push(kind);throw new Error(kind+'() is not supported.')}})
try{
 await page.goto('http://127.0.0.1:8021/')
 await page.getByLabel('账号',{exact:true}).fill('admin');await page.getByLabel('密码',{exact:true}).fill('Browser-test-only-3948');await page.getByRole('button',{name:'登录工作台 →'}).click()
 await page.getByRole('button',{name:'＋ 新建数据集',exact:true}).waitFor()
 const name='内置浏览器弹窗回归-'+Date.now()
 await page.getByRole('button',{name:'＋ 新建数据集',exact:true}).click();await page.getByLabel('名称',{exact:true}).fill(name);await page.getByLabel('语料 / 索引版本说明').fill('dialog-regression-v1');await page.getByRole('button',{name:'保存数据集',exact:true}).click();await page.getByRole('button',{name,exact:true}).click()
 await page.getByRole('button',{name:'＋ 录入样例',exact:true}).click();await page.getByLabel('问题',{exact:true}).fill('冻结版本测试问题');await page.getByLabel('标准答案',{exact:true}).fill('标准答案不应因弹窗取消而改变。');await page.getByPlaceholder('文档 ID',{exact:true}).fill('dialog-doc');await page.getByPlaceholder('子块 ID',{exact:true}).fill('dialog-chunk');await page.getByRole('button',{name:'添加',exact:true}).click();await page.getByRole('button',{name:'保存样例',exact:true}).click();await page.getByText('样例与参考证据已保存',{exact:true}).waitFor()
 await page.getByRole('button',{name:'冻结数据集版本',exact:true}).click();await page.getByLabel('版本名称',{exact:true}).fill('取消的版本');await page.getByRole('button',{name:'取消',exact:true}).click();if(await page.locator('.version-pill').count())throw Error('Cancel created a version')
 await page.getByRole('button',{name:'冻结数据集版本',exact:true}).click();await page.getByLabel('版本名称',{exact:true}).fill('v1-内置浏览器验收');await page.screenshot({path:path.join(root,'dialog-freeze-form.png')});await page.getByRole('button',{name:'确认冻结',exact:true}).click();await page.getByRole('button',{name:/▣ v1-内置浏览器验收/}).waitFor()
 await page.getByRole('button',{name:'冻结数据集版本',exact:true}).click();await page.getByLabel('版本名称',{exact:true}).fill('');await page.getByRole('button',{name:'确认冻结',exact:true}).click();await page.getByRole('button',{name:/▣ v2 ·/}).waitFor()
 await page.getByRole('button',{name:/▣ v1-内置浏览器验收/}).click();await page.getByRole('heading',{name:'冻结版本 v1-内置浏览器验收',exact:true}).waitFor();await page.getByRole('button',{name:'关闭',exact:true}).click()
 const row=page.locator('tr').filter({hasText:'冻结版本测试问题'});await row.getByRole('button',{name:'删除',exact:true}).click();await page.getByRole('button',{name:'取消',exact:true}).click();await row.waitFor();await row.getByRole('button',{name:'删除',exact:true}).click();await page.getByRole('button',{name:'确认删除',exact:true}).click();await page.getByText('暂无样例，请先录入三元组。',{exact:true}).waitFor()
 const card=page.locator('.dataset-card').filter({has:page.getByRole('button',{name,exact:true})});await card.getByRole('button',{name:'删除',exact:true}).click();await page.getByRole('button',{name:'取消',exact:true}).click();await card.waitFor();await card.getByRole('button',{name:'删除',exact:true}).click();await page.getByRole('button',{name:'确认删除',exact:true}).click();await page.getByText('数据集已删除，历史任务已保留',{exact:true}).waitFor();if(await card.count())throw Error('Dataset was not deleted')
 const calls=await page.evaluate(()=>window.nativeDialogCalls);if(calls.length||errors.length)throw Error(JSON.stringify({calls,errors}))
 fs.writeFileSync(path.join(root,'dialog-browser-validation.json'),JSON.stringify({passed:true,nativeDialogCalls:calls,runtimeErrors:errors,checks:['native prompt/confirm/alert disabled','cancel freeze does not create version','named freeze','blank name auto version','read frozen version','cancel and confirm case deletion','cancel and confirm dataset deletion']},null,2));console.log('Embedded-browser dialog regression passed: no native dialogs were called.')
}catch(e){await page.screenshot({path:path.join(root,'dialog-failure.png')});fs.writeFileSync(path.join(root,'dialog-failure.txt'),String(e)+'\n'+errors.join('\n')+'\n'+await page.locator('body').innerText());throw e}finally{await browser.close()}

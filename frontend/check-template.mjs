// Compile the runtime Vue template as part of verification, without starting a browser.
import fs from 'node:fs'
import {compile} from '@vue/compiler-dom'
import * as release2Module from './src/release2.js'
import * as experimentsModule from './src/experiments.js'
import * as gateModule from './src/gate.js'
import * as r3Module from './src/r3.js'
import * as us24Module from './src/release3-us24.js'
import * as workflowModule from './src/workflow.js'
import * as studioModule from './src/studio.js'
import * as reviewModule from './src/review-workbench.js'
const names={}
for(const [module,alias] of [[release2Module,'release2'],[experimentsModule,'experiments'],[gateModule,'gateUi'],[r3Module,'release3'],[us24Module,'release3us24'],[workflowModule,'workflow'],[studioModule,'studio'],[reviewModule,'reviewWorkbench']]){
 for(const [key,value] of Object.entries(module))names[key==='default'?alias:key]=value
}
names.createApp=options=>{compile(options.template,{onError(error){throw error}});return{mount(){console.log('Vue runtime template compiled successfully.')}}}
const source=fs.readFileSync(new URL('./src/main.js',import.meta.url),'utf8').replace(/^import .*$/gm,'')
new Function(...Object.keys(names),source)(...Object.values(names))

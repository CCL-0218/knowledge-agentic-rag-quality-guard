from pathlib import Path
root=Path(__file__).resolve().parents[1]
def edit(name,old,new):
    p=root/name;s=p.read_text(encoding='utf8')
    if new in s:return
    assert s.count(old)==1,(name,old,s.count(old))
    p.write_text(s.replace(old,new),encoding='utf8')
edit('frontend/src/main.js',"import studio, {studioOverviewView,studioDatasetsView,studioTasksView} from './studio.js'", "import studio, {studioOverviewView,studioDatasetsView,studioTasksView} from './studio.js'\nimport reviewWorkbench, {blindReviewModal,calibrationView} from './review-workbench.js'")
edit('frontend/src/main.js','workflow,studio],','workflow,studio,reviewWorkbench],')
edit('frontend/src/main.js',"audit:'操作审计'}[this.page]","audit:'操作审计',calibration:'评分可信度'}[this.page]")
edit('frontend/src/main.js',"if(page==='audit')this.audits=await this.api('/audit')", "if(page==='calibration')await this.loadCalibration();if(page==='audit')this.audits=await this.api('/audit')")
edit('frontend/src/main.js',' ${studioTasksView}', ' ${studioTasksView}\n ${calibrationView}')
edit('frontend/src/main.js','${r2Modals}','${r2Modals}${blindReviewModal}')
edit('frontend/src/main.js', '<span class="nav-label">质量治理</span>', '<button :class="{active:page===\'calibration\'}" @click="navigate(\'calibration\')"><i>◎</i>评分可信度</button><span class="nav-label">质量治理</span>')
edit('frontend/src/main.js','<button v-if="executor" :class="{active:page===\'tasks\'}"','<button :class="{active:page===\'tasks\'}"')
edit('frontend/src/studio.js','${refusalPanel}${taskHumanReviewPanel}','${refusalPanel}${reviewWorkbenchPanel}')
edit('frontend/check-template.mjs',"import * as studioModule from './src/studio.js'", "import * as studioModule from './src/studio.js'\nimport * as reviewModule from './src/review-workbench.js'")
edit('frontend/check-template.mjs',"[studioModule,'studio']", "[studioModule,'studio'],[reviewModule,'reviewWorkbench']")
print('Review and calibration UI integrated')

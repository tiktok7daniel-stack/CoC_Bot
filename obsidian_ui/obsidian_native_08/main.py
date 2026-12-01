"""Launch the standalone Qt Quick design prototype, not the original application."""
import argparse, json, sys, tempfile
from pathlib import Path
from state import State
from archive import load_catalog, verified_research
from presentation import Presentation, find_pages
ROOT=Path(__file__).resolve().parent

def main():
    p=argparse.ArgumentParser(); p.add_argument('--smoke',action='store_true'); p.add_argument('--settings',type=Path); p.add_argument('--report',type=Path); p.add_argument('--screenshots',type=Path); args=p.parse_args()
    try:
        from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl, QStandardPaths, QTimer, Qt
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuickControls2 import QQuickStyle
        from qt_models import CardListModel
    except ImportError as e:
        print('Qt runtime unavailable. Install the pinned requirements before launch.',file=sys.stderr)
        if args.report: args.report.write_text(json.dumps({'status':'BLOCKED','reason':str(e),'checks':[]},indent=2)+'\n')
        return 2
    app=QGuiApplication(sys.argv[:1]); app.setApplicationName('Obsidian Design Preview'); app.setOrganizationName('Clash Farmer Research')
    QQuickStyle.setStyle("Basic")  # Keep customized controls consistent across platforms.
    smoke_dir=tempfile.TemporaryDirectory(prefix='obsidian-smoke-') if args.smoke else None
    path=(Path(smoke_dir.name)/'preferences.json' if smoke_dir else args.settings or Path(QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation))/'preferences.json')
    data=load_catalog(ROOT); state=State(data,path,evidence_loader=lambda: verified_research(ROOT))
    view=Presentation(state); view.refresh()
    card_model=CardListModel(); card_model.sync(view.cards)
    class Bridge(QObject):
        changed=Signal()
        cardsChanged=Signal()
        def refresh(self):
            a,b=view.refresh()
            if a: self.changed.emit()
            if b:
                card_model.sync(view.cards)
                self.cardsChanged.emit()
        @Property('QVariantMap',notify=changed)
        def snapshot(self):
            return view.snapshot
        @Property('QVariantList',notify=cardsChanged)
        def cards(self): return view.cards
        @Property(QObject,constant=True)
        def cardModel(self): return card_model
        @Property('QStringList',constant=True)
        def rarities(self): return view.rarities
        @Property('QStringList',constant=True)
        def variants(self): return view.variants
        @Property('QStringList',constant=True)
        def sorts(self): return view.sorts
        @Slot(int, result=str)
        def cardIdAt(self, row): return card_model.card_id_at(row)
        @Slot(str, result='QStringList')
        def findPages(self, query): return find_pages(query)
        @Slot(str)
        def navigate(self,s): state.navigate(s); self.refresh()
        @Slot(str)
        def workspace(self,s): state.workspace(s); self.refresh()
        @Slot(str,str,bool)
        def filter(self,q,r,s): state.set_filter(q,r,s); self.refresh()
        @Slot(str,str,str,str,bool)
        def filterCatalog(self,q,v,r,sb,s): state.set_filter(q,r,s,variant=v,sort_by=sb); self.refresh()
        @Slot()
        def clearFilters(self): state.reset_filters(); self.refresh()
        @Slot(str)
        def select(self,s): state.select(s); self.refresh()
        @Slot()
        def toggleSaved(self): state.toggle_saved(); self.refresh()
        @Slot(str,bool)
        def preference(self,k,v): state.set_preference(k,v); self.refresh()
        @Slot()
        def reset(self): state.reset(); self.refresh()
        @Slot()
        def clearActivity(self): state.events.clear(); self.refresh()
        @Slot()
        def refreshEvidence(self):
            available = state.refresh_evidence()
            state.notice = 'Archived results verified.' if available else 'Archived results unavailable. Check the original evidence files.'
            self.refresh()
        @Slot(QUrl)
        def export(self,url):
            if url.isLocalFile(): state.export(url.toLocalFile()); self.refresh()
    bridge=Bridge(); engine=QQmlApplicationEngine(); engine.rootContext().setContextProperty('bridge',bridge)
    warnings=[]
    engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
    engine.load(QUrl.fromLocalFile(str(ROOT/'qml'/'Main.qml')))
    report={'status':'FAIL','checks':[],'warnings':warnings}
    def save_report():
        if args.report: args.report.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    if not engine.rootObjects():
        report['reason']='QML root object failed to load'; save_report(); return 1
    if args.smoke:
        win=engine.rootObjects()[0]
        if args.screenshots: args.screenshots.mkdir(parents=True,exist_ok=True)
        try:
            from PySide6 import __version__ as pyside_version
        except Exception:
            pyside_version='unknown'
        report['runtime']={
            'pyside6':pyside_version,
            'graphics_api':str(win.rendererInterface().graphicsApi()),
            'device_pixel_ratio':win.devicePixelRatio(),
        }
        def require(label, condition):
            report['checks'].append({'name':label,'pass':bool(condition)})
        def obj(name):
            result=win.findChild(QObject,name)
            if result is None: raise RuntimeError('Missing QML object: '+name)
            return result
        def snap(name):
            if args.screenshots:
                im=win.grabWindow()
                require('Screenshot '+name,not im.isNull() and im.save(str(args.screenshots/(name+'.png'))))
        def choose():
            require('Root window visible',win.isVisible())
            # Invoke exposed QML control signal; actual mouse/keyboard tests are separate.
            obj('chooseRoyale').clicked.emit()
            require('Workspace chosen',state.settings['workspace']=='royale')
            require('Collection loaded',len(view.cards)==len(data['cards']) and len(view.cards)>0)
        def collection():
            obj('navCollection').clicked.emit()
            require('Collection navigation',state.settings['page']=='Collection')
            snap('collection')
        def search():
            control=obj('cardSearch'); control.setProperty('text','Knight'); control.textEdited.emit()
            require('Search event',state.query=='Knight' and len(view.cards)>0 and all('knight' in c['name'].lower() for c in view.cards))
            bridge.select('knight'); require('Detail selection',state.detail().get('id')=='knight')
            obj('saveCard').clicked.emit(); require('Saved preference', 'knight' in state.settings['saved'])
        def settings():
            obj('navSettings').clicked.emit(); require('Settings navigation',state.settings['page']=='Settings')
            bridge.preference('large_text',True); bridge.preference('reduced_motion',True)
            require('Preferences reloaded',State(data,path).settings['reduced_motion'])
            snap('settings')
        def command_search():
            obj('commandTrigger').clicked.emit()
            control=obj('commandInput'); control.setProperty('text','  over  ')
            control.accepted.emit()
            require('Command search navigation',state.settings['page']=='Overview')
        def resize():
            win.resize(960,640); bridge.navigate('Overview')
        def finish():
            require('Minimum viewport',win.width()==960 and win.height()==640)
            snap('overview-compact'); require('No QML warnings',not warnings)
            report['status']='PASS' if all(c['pass'] for c in report['checks']) else 'FAIL'; save_report(); app.exit(0 if report['status']=='PASS' else 1)
        steps=iter([choose,collection,search,settings,command_search,resize,finish])
        def next_step():
            try:
                fn=next(steps); fn()
                if fn is not finish: QTimer.singleShot(300,next_step)
            except Exception as e:
                report['reason']=str(e); save_report(); app.exit(1)
        QTimer.singleShot(500,next_step)
        def timeout():
            report['reason']='Native smoke timed out'; save_report(); app.exit(1)
        QTimer.singleShot(15000,timeout)
    result=app.exec()
    if args.smoke and (report['status']!='PASS' or warnings):
        report['status']='FAIL'; save_report(); result=1
    if warnings: print('\n'.join(warnings),file=sys.stderr)
    if smoke_dir: smoke_dir.cleanup()
    return result
if __name__=='__main__': raise SystemExit(main())

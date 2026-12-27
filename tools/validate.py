#!/usr/bin/env python3
"""Static checks for generated Safari content blockers and project integration."""
import json, plistlib, re, sys, yaml
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "filters"))
import compile as filter_compiler
root=Path(__file__).resolve().parents[1]
errors=[]
def err(x): errors.append(x)

config=json.loads((root/'filters/sources.json').read_text())
limit=config['maxRulesPerBlocker']
manifest=json.loads((root/'App/FilterManifest.json').read_text())
valid_actions={'block','block-cookies','css-display-none','ignore-previous-rules','make-https'}
valid_resources={'document','image','style-sheet','script','font','media','raw','svg-document','popup','ping','fetch','websocket','other'}
valid_trigger={'url-filter','url-filter-is-case-sensitive','resource-type','load-type','load-context','if-domain','unless-domain','if-top-url','unless-top-url','top-url-filter-is-case-sensitive','if-frame-url','unless-frame-url','frame-url-filter-is-case-sensitive','request-method'}
valid_action={'type','selector'}
total=0
for name,b in config['blockers'].items():
 p=root/b['output']
 if not p.exists(): err(f'missing {p}'); continue
 try: rules=json.loads(p.read_text())
 except Exception as e: err(f'{name}: invalid json {e}'); continue
 if not isinstance(rules,list): err(f'{name}: not array'); continue
 if len(rules)>limit: err(f'{name}: {len(rules)} over {limit}')
 if manifest['blockers'].get(name,{}).get('rules')!=len(rules): err(f'{name}: manifest count mismatch')
 if manifest['blockers'].get(name,{}).get('bytes')!=p.stat().st_size: err(f'{name}: manifest bytes mismatch')
 total += len(rules)
 for i,r in enumerate(rules):
  if set(r)!= {'trigger','action'}: err(f'{name}[{i}]: keys'); break
  trig,act=r['trigger'],r['action']
  if not trig.get('url-filter'): err(f'{name}[{i}]: empty url-filter'); break
  if not filter_compiler.safari_regex_supported(trig['url-filter']):
   err(f'{name}[{i}]: safari-incompatible url-filter'); break
  condition_keys={'if-domain','unless-domain','if-top-url','unless-top-url','if-frame-url','unless-frame-url'}&set(trig)
  if len(condition_keys)>1: err(f'{name}[{i}]: multiple conditions {sorted(condition_keys)}'); break
  bad_condition = False
  for key in ('if-top-url','unless-top-url','if-frame-url','unless-frame-url'):
   if key in trig and (not isinstance(trig[key],list) or any(not isinstance(x,str) or not filter_compiler.safari_regex_supported(x) for x in trig[key])):
    err(f'{name}[{i}]: bad regex list {key}')
    bad_condition = True
    break
  if bad_condition: break
  if set(trig)-valid_trigger: err(f'{name}[{i}]: bad trigger keys {set(trig)-valid_trigger}'); break
  if set(act)-valid_action: err(f'{name}[{i}]: bad action keys'); break
  if act.get('type') not in valid_actions: err(f'{name}[{i}]: bad action {act.get("type")}'); break
  if set(trig.get('resource-type',[]))-valid_resources: err(f'{name}[{i}]: bad resource types'); break
  if act.get('type')=='css-display-none' and not act.get('selector'): err(f'{name}[{i}]: empty selector'); break
  for key in ('if-domain','unless-domain'):
   if key in trig and any((not isinstance(d,str)) or not re.fullmatch(r'\*[a-z0-9][a-z0-9.-]*',d) for d in trig[key]):
    err(f'{name}[{i}]: bad {key}'); break

proj=yaml.safe_load((root/'project.yml').read_text())
targets=proj['targets']
for t in targets:
 if t=='UltimateBlocker': continue
 if t in ('UltimateBlockerYouTube','UltimateBlockerAdvanced'): continue
 attrs=targets[t].get('templateAttributes')
 if attrs:
  d=root/'Extensions/Blockers'/attrs['name']
  if not (d/'Info.plist').exists(): err(f'missing plist {d}')
  if not (d/'blockerList.json').exists(): err(f'missing rules {d}')
  plist=plistlib.loads((d/'Info.plist').read_bytes())
  # xcodegen properties override these, but stale display text is confusing if inspected directly.
  if attrs['title'] not in str(plist): err(f'{attrs["name"]}: title mismatch')

swift=(root/'Shared/Extensions.swift').read_text()
ids=set(re.findall(r'com\.ka0923s\.ultimateblocker\.([a-z]+)',swift))
expected={'youtube','advanced'}
for t,x in targets.items():
 if t=='UltimateBlocker': continue
 if t in ('UltimateBlockerYouTube','UltimateBlockerAdvanced'): continue
 expected.add(x['templateAttributes']['id'])
if ids!=expected: err(f'extension id mismatch swift={sorted(ids)} project={sorted(expected)}')

for extension_dir in [root/'Extensions/YouTube', root/'Extensions/Advanced']:
 if not (extension_dir/'Info.plist').exists(): err(f'missing plist {extension_dir}')
 web_manifest=json.loads((extension_dir/'Resources/manifest.json').read_text())
 if web_manifest.get('manifest_version')!=3 or not web_manifest.get('content_scripts'): err(f'{extension_dir.name}: bad web-extension manifest')
 resources=set()
 for script in web_manifest.get('background',{}).get('scripts',[]): resources.add(script)
 for content_script in web_manifest.get('content_scripts',[]):
  for script in content_script.get('js',[]): resources.add(script)
 for entry in web_manifest.get('web_accessible_resources',[]):
  for resource in entry.get('resources',[]): resources.add(resource)
 popup=web_manifest.get('action',{}).get('default_popup')
 if popup: resources.add(popup)
 for resource in sorted(resources):
  if not (extension_dir/'Resources'/resource).exists(): err(f'{extension_dir.name}: missing manifest resource {resource}')
advanced_manifest=json.loads((root/'Extensions/Advanced/Resources/manifest.json').read_text())
background_scripts=advanced_manifest.get('background',{}).get('scripts',[])
if background_scripts[:4]!=['advanced-css-rules.js','advanced-scriptlet-rules.js','advanced-inline-rules.js','advanced-procedural-rules.js'] or background_scripts[-1:]!=['background.js']:
 err('Advanced: rule data must load before background.js')
def assigned_json(path,prefix):
 text=path.read_text()
 # Payloads are emitted as JSON.parse("<encoded-json>") scripts: parsing the
 # double-encoded string is cheaper per frame than compiling a giant object
 # literal. Validate by unwrapping both layers.
 if text.startswith(prefix.split('=')[0].rstrip()+'=JSON.parse('):
  try:
   inner=json.loads(text[text.index('JSON.parse(')+len('JSON.parse('):text.rindex(');')])
   return json.loads(inner)
  except Exception as e: err(f'{path.name}: invalid json {e}'); return []
 if not text.startswith(prefix) or not text.rstrip().endswith(';'):
  err(f'{path.name}: bad assignment wrapper'); return []
 try: return json.loads(text[len(prefix):].strip()[:-1])
 except Exception as e: err(f'{path.name}: invalid json {e}'); return []

def valid_advanced_domain(d):
 if not isinstance(d,str): return False
 if d.endswith('>>'): d=d[:-2]
 if d=='*': return True
 if len(d)>2 and d.startswith('/') and d.endswith('/'):
  try: re.compile(d[1:-1]); return True
  except re.error: return False
 if d.endswith('.*'): d=d[:-2]
 return bool(re.fullmatch(r'[a-z0-9.-]+',d))

advanced_rules=assigned_json(root/'Extensions/Advanced/Resources/advanced-css-rules.js','globalThis.ultimateBlockerCssRules = ')
if not isinstance(advanced_rules,list) or any(not isinstance(x.get('domains'),list) or not x.get('css') for x in advanced_rules): err('advanced-css-rules.js: bad structure')
else:
 seen_advanced=set()
 for i,x in enumerate(advanced_rules):
  key=json.dumps(x,sort_keys=True,separators=(',',':'))
  if key in seen_advanced: err(f'advanced-rules[{i}]: duplicate'); break
  seen_advanced.add(key)
  if not x['domains'] or any(not valid_advanced_domain(d) for d in x['domains']): err(f'advanced-rules[{i}]: bad domains'); break
  if '{' not in x['css'] or '}' not in x['css'] or filter_compiler.CSS_DISPLAY_NONE_INJECTION.match(x['css'].strip()): err(f'advanced-rules[{i}]: bad css'); break

scriptlet_entries=assigned_json(root/'Extensions/Advanced/Resources/advanced-scriptlet-rules.js','globalThis.ultimateBlockerScriptletRules = ')
scriptlet_count=0
if not isinstance(scriptlet_entries,list): err('advanced-scriptlet-rules.js: not array')
else:
 for i,x in enumerate(scriptlet_entries):
  if not isinstance(x.get('domains'),list) or not x['domains'] or any(not valid_advanced_domain(d) for d in x['domains']): err(f'advanced-scriptlets[{i}]: bad domains'); break
  if not isinstance(x.get('scriptlets'),list) or not x['scriptlets']: err(f'advanced-scriptlets[{i}]: empty scriptlets'); break
  for sc in x['scriptlets']:
   if not re.fullmatch(r'[A-Za-z0-9._-]+',sc.get('name','')) or not isinstance(sc.get('args'),list) or any(not isinstance(a,str) for a in sc['args']):
    err(f'advanced-scriptlets[{i}]: bad scriptlet'); break
   scriptlet_count += 1
  else:
   continue
  break
inline_payload=assigned_json(root/'Extensions/Advanced/Resources/advanced-inline-rules.js','globalThis.ultimateBlockerInlineRules = ')
inline_count=0
inline_entries=inline_payload.get('e') if isinstance(inline_payload,dict) else None
if not isinstance(inline_entries,list) or not all(isinstance(inline_payload.get(key),list) for key in ('x','xi','y','yi','w')):
 err('advanced-inline-rules.js: bad preindexed structure')
elif len(inline_payload['x'])!=len(inline_payload['xi']) or len(inline_payload['y'])!=len(inline_payload['yi']):
 err('advanced-inline-rules.js: index length mismatch')
else:
 for i,x in enumerate(inline_entries):
  if 'domains' in x and (not isinstance(x.get('domains'),list) or not x['domains'] or any(not valid_advanced_domain(d) for d in x['domains'])): err(f'advanced-inline[{i}]: bad domains'); break
  if not isinstance(x.get('scripts'),list) or not x['scripts']: err(f'advanced-inline[{i}]: empty scripts'); break
  for script in x['scripts']:
   if not isinstance(script.get('code'),str) or len(script['code'])<8 or len(script['code'])>100000:
    err(f'advanced-inline[{i}]: bad code'); break
   inline_count += 1
  else:
   continue
  break
procedural_payload=assigned_json(root/'Extensions/Advanced/Resources/advanced-procedural-rules.js','globalThis.ultimateBlockerProceduralRules = ')
procedural_count=0
procedural_entries=procedural_payload.get('e') if isinstance(procedural_payload,dict) else None
if not isinstance(procedural_entries,list) or not all(isinstance(procedural_payload.get(key),list) for key in ('x','xi','y','yi','w')):
 err('advanced-procedural-rules.js: bad preindexed structure')
elif len(procedural_payload['x'])!=len(procedural_payload['xi']) or len(procedural_payload['y'])!=len(procedural_payload['yi']):
 err('advanced-procedural-rules.js: index length mismatch')
else:
 index_valid=True
 for indexes in procedural_payload['xi']+procedural_payload['yi']:
  if not isinstance(indexes,list) or any(not isinstance(index,int) or index<0 or index>=len(procedural_entries) for index in indexes):
   index_valid=False; break
 if not index_valid: err('advanced-procedural-rules.js: bad entry index')
 for i,x in enumerate(procedural_entries):
  if 'domains' in x and (not isinstance(x.get('domains'),list) or not x['domains'] or any(not valid_advanced_domain(d) for d in x['domains'])): err(f'advanced-procedural[{i}]: bad domains'); break
  if not isinstance(x.get('rules'),list) or not x['rules']: err(f'advanced-procedural[{i}]: empty rules'); break
  for rule in x['rules']:
   css=rule.get('css')
   if not isinstance(css,str) or len(css)<8 or len(css)>10000:
    err(f'advanced-procedural[{i}]: bad css rule'); break
   if not isinstance(rule.get('excluded',[]),list) or any(not valid_advanced_domain(d) for d in rule.get('excluded',[])):
    err(f'advanced-procedural[{i}]: bad rule exclusions'); break
   procedural_count += 1
  else:
   continue
  break
advanced_url_rules=assigned_json(root/'Extensions/Advanced/Resources/advanced-removeparam-rules.js','globalThis.ultimateBlockerRemoveparamRules = ')
if not isinstance(advanced_url_rules,dict):
 err('advanced-removeparam-rules.js: bad structure')
else:
 required_sections=['urlskip','uritransform','replace','methodBlock','csp','headerBlock','permissions','navigationBlock','networkBlock']
 if not isinstance(advanced_url_rules.get('global'),list) or not isinstance(advanced_url_rules.get('sites'),list) or not isinstance(advanced_url_rules.get('regex'),list) or not isinstance(advanced_url_rules.get('exceptionEntries'),list):
  err('advanced-removeparam-rules.js: bad removeparam structure')
 else:
  for i,entry in enumerate(advanced_url_rules['regex']+advanced_url_rules['exceptionEntries']):
   if not isinstance(entry,dict) or not isinstance(entry.get('pattern'),str) or not isinstance(entry.get('target'),str):
    err(f'advanced-removeparam-rules.js: bad regex entry {i}')
    break
   try:
    re.compile(entry['pattern'])
    re.compile(entry['target'])
   except re.error:
    err(f'advanced-removeparam-rules.js: invalid regex entry {i}')
    break
   if any(not isinstance(entry.get(key),list) for key in ('domains','notDomains','to','types')) or not isinstance(entry.get('targetHost'),str):
    err(f'advanced-removeparam-rules.js: bad regex scope {i}')
    break
 for section in required_sections:
  value=advanced_url_rules.get(section)
  if not isinstance(value,dict) or not isinstance(value.get('entries'),list):
   err(f'advanced-removeparam-rules.js: bad {section} structure')
   continue
  for entry in value['entries']:
   if not isinstance(entry,dict) or ('target' in entry and not isinstance(entry['target'],str)):
    err(f'advanced-removeparam-rules.js: bad {section} entry')
    break
 network_block=advanced_url_rules.get('networkBlock',{})
 for host_key in ('popupHosts','popupExceptionHosts','popupInfrastructureHosts'):
  hosts=network_block.get(host_key) if isinstance(network_block,dict) else None
  if not isinstance(hosts,list) or any(not isinstance(host,str) or not re.fullmatch(r'[a-z0-9.-]+',host) or host.startswith(('.','-')) or host.endswith(('.','-')) for host in hosts):
   err(f'advanced-removeparam-rules.js: bad {host_key} structure')
 surrogate_redirects=advanced_url_rules.get('surrogateRedirects')
 if not isinstance(surrogate_redirects,dict) or not surrogate_redirects or any(not isinstance(value,list) or len(value)!=2 or not isinstance(value[0],str) or not isinstance(value[1],list) for value in surrogate_redirects.values()):
  err('advanced-removeparam-rules.js: bad surrogateRedirects structure')
 removeparam_count=len(advanced_url_rules.get('global',[]))+sum(len(site.get('params',[])) for site in advanced_url_rules.get('sites',[]) if isinstance(site,dict))+len(advanced_url_rules.get('regex',[]))+len(advanced_url_rules.get('exceptionEntries',[]))
 expected_counts={
  'removeparamRules':removeparam_count,
  'urlskipRules':len(advanced_url_rules['urlskip']['entries']),
  'uritransformRules':len(advanced_url_rules['uritransform']['entries']),
  'replaceRules':len(advanced_url_rules['replace']['entries']),
  'methodBlockRules':len(advanced_url_rules['methodBlock']['entries']),
  'cspRules':len(advanced_url_rules['csp']['entries']),
  'headerBlockRules':len(advanced_url_rules['headerBlock']['entries']),
  'permissionRules':len(advanced_url_rules['permissions']['entries']),
  'navigationBlockRules':len(advanced_url_rules['navigationBlock']['entries']),
  'networkBlockRules':len(advanced_url_rules['networkBlock']['entries'])+len(advanced_url_rules['networkBlock'].get('popupHosts',[])),
 }
 for key,count in expected_counts.items():
  if manifest.get('advanced',{}).get(key)!=count: err(f'advanced manifest {key} mismatch')

advanced_manifest=manifest.get('advanced',{})
advanced_total=len(advanced_rules)+scriptlet_count+inline_count+procedural_count+sum(advanced_manifest.get(key,0) for key in ('removeparamRules','urlskipRules','uritransformRules','replaceRules','methodBlockRules','cspRules','headerBlockRules','permissionRules','navigationBlockRules','networkBlockRules'))
if advanced_manifest.get('cssRules')!=len(advanced_rules) or advanced_manifest.get('scriptletRules')!=scriptlet_count or advanced_manifest.get('inlineRules')!=inline_count or advanced_manifest.get('proceduralRules')!=procedural_count or advanced_manifest.get('rules')!=advanced_total: err('advanced manifest count mismatch')
library=(root/'Extensions/Advanced/Resources/advanced-scriptlets.js').read_text()
supported=set()
if not re.search(r'globalThis\.ultimateBlockerScriptlets\s*=\s*scriptlets\s*;',library) or re.search(r'^(import|export)\s',library,re.M): err('advanced-scriptlets.js: bad classic-script wrapper')
else:
 map_start=re.search(r'var\s+scriptletsMap\s*=\s*\{',library)
 end=library.find('};',map_start.end() if map_start else -1)
 if map_start and end>map_start.end():
  segment=library[map_start.end():end]
  for m in re.finditer(r'(?:^|,)\s*(?:"([^"]+)"|([A-Za-z0-9_$-]+))\s*:',segment):
   supported.add(m.group(1) or m.group(2))
 used={sc['name'] for entry in scriptlet_entries for sc in entry.get('scriptlets',[]) if isinstance(sc,dict)}
 missing=sorted(used-supported)
 if missing: err('advanced-scriptlets.js: missing implementations for '+','.join(missing[:8]))
core_payload=assigned_json(root/'Extensions/Advanced/Resources/advanced-scriptlet-core-rules.js','globalThis.ultimateBlockerScriptletCoreRules = ')
if not isinstance(core_payload,dict):
 err('advanced-scriptlet-core-rules.js: bad structure')
else:
 names=core_payload.get('n')
 entries=core_payload.get('e')
 scriptlets=core_payload.get('s')
 exact=core_payload.get('x')
 exact_indexes=core_payload.get('xi')
 entity=core_payload.get('y')
 entity_indexes=core_payload.get('yi')
 if not all(isinstance(value,list) for value in (names,entries,scriptlets,exact,exact_indexes,entity,entity_indexes,core_payload.get('w'))):
  err('advanced-scriptlet-core-rules.js: missing index arrays')
 else:
  if len(exact)!=len(exact_indexes) or len(entity)!=len(entity_indexes): err('advanced-scriptlet-core-rules.js: domain index length mismatch')
  bad_reference=False
  for packed in scriptlets:
   if not isinstance(packed,list) or len(packed)<2 or not isinstance(packed[0],int) or packed[0]<0 or packed[0]>=len(names) or not isinstance(packed[1],list):
    bad_reference=True; break
  if bad_reference: err('advanced-scriptlet-core-rules.js: bad packed scriptlet')
  for entry in entries:
   if not isinstance(entry,dict) or any(not isinstance(index,int) or index<0 or index>=len(scriptlets) for index in entry.get('s',[])):
    bad_reference=True; break
  if bad_reference: err('advanced-scriptlet-core-rules.js: bad scriptlet reference')
  core_names={names[packed[0]] for packed in scriptlets if isinstance(packed,list) and len(packed)>=2 and isinstance(packed[0],int) and 0<=packed[0]<len(names)}
  core_missing=sorted(core_names-supported)
  if core_missing: err('advanced-scriptlets.js: missing early implementations for '+','.join(core_missing[:8]))
xcstrings=json.loads((root/'App/Localizable.xcstrings').read_text())
for key,value in xcstrings.get('strings',{}).items():
 for language in ('ja','ru'):
  localized=value.get('localizations',{}).get(language,{}).get('stringUnit',{}).get('value')
  if not localized: err(f'Localizable.xcstrings: missing {language} translation for {key!r}')
print(f'validated {total} rules across {len(config["blockers"])} content blockers')
if errors:
 print('\n'.join(errors)); sys.exit(1)
print('static validation OK')

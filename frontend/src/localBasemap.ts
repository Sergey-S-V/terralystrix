import * as maplibregl from 'maplibre-gl'
import {Protocol} from 'pmtiles'
const protocol=new Protocol()
maplibregl.addProtocol('pmtiles',protocol.tile)
const ids=['local-land','local-sites','local-water','local-water-lines','local-buildings','local-streets-case','local-streets','local-rail']
const text=(value:string)=>value.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
export function localBasemap(map:maplibregl.Map,data:any,visible:boolean){
 const current=map.getSource('local-basemap') as any
 const url=data?'pmtiles://'+location.origin+data.tiles_url:''
 if(current&&current.url!==url){for(const id of ids)if(map.getLayer(id))map.removeLayer(id);map.removeSource('local-basemap')}
 if(data&&!map.getSource('local-basemap')){
  map.addSource('local-basemap',{type:'vector',url,bounds:data.bounds,attribution:text(data.attribution)})
  const before=map.getLayer('territory-line')?'territory-line':map.getLayer('russia-line')?'russia-line':undefined
  const add=(layer:any)=>map.addLayer({...layer,source:'local-basemap',layout:{...(layer.layout??{}),visibility:visible?'visible':'none'}},before)
  add({id:'local-land',type:'fill','source-layer':'land',paint:{'fill-color':['match',['get','kind'],'forest','#d7e6d2','park','#d5e7d2','grass','#dce9d7','#e7ece3'],'fill-opacity':.75}})
  add({id:'local-sites',type:'fill','source-layer':'sites',paint:{'fill-color':'#dfdfd1','fill-opacity':.6}})
  add({id:'local-water',type:'fill','source-layer':'water_polygons',paint:{'fill-color':'#acd2df'}})
  add({id:'local-water-lines',type:'line','source-layer':'water_lines',paint:{'line-color':'#9dc8d9','line-width':['interpolate',['linear'],['zoom'],10,.5,16,3]}})
  add({id:'local-buildings',type:'fill','source-layer':'buildings',minzoom:12,paint:{'fill-color':'#c9c5ba','fill-outline-color':'#b9b5aa'}})
  const width:any=['interpolate',['linear'],['zoom'],10,1,14,3,17,8]
  add({id:'local-streets-case',type:'line','source-layer':'streets',paint:{'line-color':'#c5c5bc','line-width':['+',width,1.4]}})
  add({id:'local-streets',type:'line','source-layer':'streets',paint:{'line-color':['match',['get','kind'],'motorway','#edc481','trunk','#f0d4a2','primary','#f3e0bb','#fafaf6'],'line-width':width}})
  add({id:'local-rail',type:'line','source-layer':'streets',filter:['==',['get','rail'],true],paint:{'line-color':'#8e959a','line-width':1,'line-dasharray':[2,2]}})
 }
 for(const id of ids)if(map.getLayer(id))map.setLayoutProperty(id,'visibility',visible?'visible':'none')
}

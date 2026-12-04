import {CircleHelp} from 'lucide-react'
import {useId,useState,useRef,useLayoutEffect} from 'react'

export default function HelpTip({children:childText,text}:{children?:string;text?:string}){
 const children=childText??text??''
 const [open,setOpen]=useState(false),id=useId(),trigger=useRef<HTMLButtonElement>(null),popover=useRef<HTMLSpanElement>(null),pinned=useRef(false)
 const [position,setPosition]=useState({left:12,top:12,width:280})
 const close=()=>{pinned.current=false;setOpen(false)}
 useLayoutEffect(()=>{
  if(!open)return
  const place=()=>{if(!trigger.current||!popover.current)return;const bounds=trigger.current.getBoundingClientRect(),width=Math.min(280,window.innerWidth-24),height=popover.current.getBoundingClientRect().height;setPosition({width,left:Math.max(12,Math.min(bounds.left,window.innerWidth-width-12)),top:Math.max(12,bounds.bottom+8+height<=window.innerHeight-12?bounds.bottom+8:bounds.top-height-8)})}
  place();window.addEventListener('resize',place);window.addEventListener('scroll',place,true)
  return()=>{window.removeEventListener('resize',place);window.removeEventListener('scroll',place,true)}
 },[open,children])
 return <span className={'help-tip'+(open?' help-tip-open':'')} onMouseEnter={()=>setOpen(true)} onMouseLeave={()=>{if(!pinned.current)setOpen(false)}}><button ref={trigger} type="button" className="help-tip-trigger" aria-label="Пояснение" aria-expanded={open} aria-describedby={id} onClick={e=>{e.preventDefault();e.stopPropagation();pinned.current=true;setOpen(true)}} onFocus={()=>setOpen(true)} onBlur={close} onKeyDown={e=>{if(e.key==='Escape'){e.stopPropagation();close()}}}><CircleHelp size={16}/></button><span ref={popover} id={id} role="tooltip" className="help-tip-popover" style={{position:'fixed',...position,right:'auto',maxHeight:'calc(100vh - 24px)',overflowY:'auto'}}>{children}</span></span>
}

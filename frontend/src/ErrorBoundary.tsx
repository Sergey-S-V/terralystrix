import {Component,type ReactNode} from 'react'
import {Button} from './components/ui/button'

export default class ErrorBoundary extends Component<{children:ReactNode},{error?:Error}>{
 state:{error?:Error}={}
 static getDerivedStateFromError(error:Error){return {error}}
 render(){
  if(!this.state.error)return this.props.children
  return <main className="page panel stack" role="alert"><h2>Не удалось показать этот экран</h2><p>В данных раздела возникла ошибка. Сохранённые исследования доступны после повторного открытия приложения.</p><div className="row"><Button onClick={()=>this.setState({error:undefined})}>Попробовать снова</Button><Button variant="outline" onClick={()=>window.location.reload()}>Перезагрузить приложение</Button></div><details><summary>Подробности для диагностики</summary><pre>{this.state.error.message}</pre></details></main>
 }
}

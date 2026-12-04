import {errorHelp} from './errorHelp'
import {Button} from './components/ui/button'
export default function ErrorFeedback({error,onRetry}:{error:unknown;onRetry?:()=>void}){
 const {message,next}=errorHelp(error)
 return <div className="error error-feedback" role="alert"><b>{message}</b><p><strong>Что сделать:</strong> {next}</p>{onRetry&&<Button size="sm" variant="outline" onClick={onRetry}>Повторить загрузку</Button>}</div>
}

import React, { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { apiFetch, apiDownload } from '../lib/api';

type Item = {employee_id:string; full_name:string; period:string; state:string; revision:number; deadline?:string};
type Day = {date:string; unexcused?:boolean; scheduled:boolean; target:number; shift_start:string; shift_end:string; lunch:number; hours:number|null;
  check_in:string; check_out:string; raw_in:string; raw_out:string; reason:string|null; late:number; early:number; version:string;
  leave:{leave_type:string; start_time:string|null; end_time:string|null; leave_hours:number|null}[];
  ot:{start_time:string|null; end_time:string|null}|null; ot_minutes:number};
type Change = {change_id:string; work_date:string; original_in:string|null; original_out:string|null; new_in:string; new_out:string;
  actor:string; approved_by:string|null; reason:string; state:string};
type Detail = Item & {days:Day[]; changes:Change[]; history:{action:string; note:string; created:string; actor:string}[]};
type Flag = {employee_id:string;full_name:string;work_date:string;code:string;detail:string;reviewed_by:string|null;review_note:string|null};
type List = {items:Item[];hr:boolean;meta:{closed_at?:string;deadline?:string};requests:{change_id:string;employee_id:string;work_date:string;reason:string}[]};
const labels:Record<string,string>={draft:'Chưa gửi',sent:'Chờ xác nhận',reported:'Có báo cáo sai lệch',reconfirm:'Chờ xác nhận lại',
 confirmed:'Đã xác nhận',applied:'Đã áp dụng',pending:'Chờ HR khác duyệt',rejected:'Đã từ chối',report:'Báo sai lệch',reply:'HR trả lời',
 confirm:'Xác nhận',ot:'Khung OT',annual:'Phép năm',unpaid:'Không lương',sick:'Nghỉ ốm',personal:'Việc riêng'};
const btn='rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-semibold hover:bg-slate-50 disabled:opacity-50';
const field='rounded-lg border border-slate-300 px-2 py-2 text-sm';
const box='space-y-4 rounded-xl border bg-white p-5';
const td='border-b px-2 py-2';

export function TimesheetsPage(){
  const {user,selectedPeriod}=useAuth();
  const [params,setParams]=useSearchParams();
  const period=params.get('period')||selectedPeriod;
  const [list,setList]=useState<List|null>(null);
  const [flags,setFlags]=useState<Flag[]>([]);
  const [detail,setDetail]=useState<Detail|null>(null);
  const [filter,setFilter]=useState('all');
  const [query,setQuery]=useState('');
  const [deadline,setDeadline]=useState('');
  const [note,setNote]=useState('');
  const [day,setDay]=useState('');
  const [ci,setCi]=useState('');
  const [co,setCo]=useState('');
  const [busy,setBusy]=useState(false);
  const [msg,setMsg]=useState('');
  const [showReport,setShowReport]=useState(false);
  const seq=useRef(0);
  const detailSeq=useRef(0);
  async function load(){
    const id=++seq.current;
    const value=await apiFetch<List>('/timesheets/'+period);
    if(id!==seq.current) return;
    setList(value);
    setDeadline(value.meta.deadline||'');
    if(value.hr){
      const items=await apiFetch<Flag[]>('/timesheets/'+period+'/flags');
      if(id===seq.current) setFlags(items);
    }
  }
  async function open(p:string,emp:string,date=''){
    const id=++detailSeq.current;
    const d=await apiFetch<Detail>('/timesheets/'+p+'/staff/'+encodeURIComponent(emp));
    if(id!==detailSeq.current) return;
    setDetail(d); setShowReport(false); setNote('');
    chooseDay(d,date||d.days[0]?.date||'');
  }
  function chooseDay(d:Detail,date:string){
    setDay(date);
    const row=d.days.find(x=>x.date===date);
    setCi(row?.check_in||''); setCo(row?.check_out||'');
  }
  useEffect(()=>{
    setDetail(null);setFlags([]);setList(null);setMsg('');
    load().then(()=>{const emp=params.get('employee'); if(emp) return open(period,emp,params.get('day')||'');})
      .catch(e=>setMsg(e.message));
    return ()=>{seq.current++;detailSeq.current++;};
  },[period,params.get('employee'),params.get('day')]);
  async function run(fn:()=>Promise<unknown>,success=''){
    setBusy(true);setMsg('');
    try{await fn();if(success)setMsg(success);}catch(e){setMsg(e instanceof Error?e.message:'Thao tác thất bại');}
    finally{setBusy(false);}
  }
  async function post(path:string,body:unknown,refresh=true){
    await apiFetch('/timesheets/'+path,{method:'POST',body:JSON.stringify(body)});
    await load();
    if(refresh && detail) await open(detail.period,detail.employee_id,day);
  }
  const base=detail?detail.period+'/staff/'+encodeURIComponent(detail.employee_id):'';
  const chosen=detail?.days.find(x=>x.date===day);
  const total=detail?.days.reduce((n,d)=>n+(d.hours||0),0)||0;
  const own=detail?.employee_id===user?.employee_id;
  const listItems=(list?.items||[]).filter(i=>(filter==='all'||(filter==='overdue'?i.period<period:i.state===filter))
    &&(i.full_name+' '+i.employee_id).toLocaleLowerCase().includes(query.toLocaleLowerCase()));
  return <main className="space-y-5">
    <h1 className="text-2xl font-bold">Xác nhận công tháng</h1>
    {msg&&<p role="status" className="rounded-lg bg-blue-50 p-3">{msg}</p>}
    <section className={box}><div className="flex flex-wrap items-end gap-3">
      <label>Kỳ công <input className={field} type="month" value={period} disabled={busy} onChange={e=>e.target.value&&setParams({period:e.target.value})}/></label>
      {list?.hr&&<><label>Hạn xác nhận <input className={field} type="date" disabled={!!list.meta.closed_at} value={deadline} onChange={e=>setDeadline(e.target.value)}/></label>
        <button className={btn} disabled={busy||!deadline||!!list.meta.closed_at} onClick={()=>run(()=>post(period+'/send',{deadline}),'Đã gửi bảng công.')}>Gửi bảng công</button>
        <button className={btn} disabled={busy||!!list.meta.closed_at||!list.meta.deadline} onClick={()=>window.confirm('Chốt số liệu và trạng thái xác nhận của kỳ này?')&&run(()=>post(period+'/close',{}),'Đã chốt kỳ.')}>Chốt kỳ</button>
        <button className={btn} disabled={busy||!list.meta.closed_at} onClick={()=>run(()=>apiDownload('/timesheets/'+period+'/export','bang-cong-'+period+'.xlsx'))}>Xuất bảng công</button></>}
      {list?.meta.closed_at&&<b>Kỳ đã chốt</b>}</div>
      {list?.meta.deadline&&<p>Hạn xác nhận {list.meta.deadline}</p>}
      <div className="flex flex-wrap gap-3"><input className={field} placeholder="Tên hoặc mã nhân viên" value={query} onChange={e=>setQuery(e.target.value)}/>
      <select aria-label="Trạng thái" className={field} value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">Mọi trạng thái</option>
      {['draft','sent','reported','reconfirm','confirmed'].map(k=><option key={k} value={k}>{labels[k]}</option>)}<option value="overdue">Tồn từ kỳ trước</option></select></div>
      <div className="max-h-80 overflow-auto"><table className="w-full text-left text-sm"><thead><tr>{['Nhân viên','Kỳ','Trạng thái','Hạn',''].map(h=><th key={h} className={td}>{h}</th>)}</tr></thead>
      <tbody>{listItems.map(i=><tr key={i.period+i.employee_id}><td className={td}>{i.full_name} · {i.employee_id}</td><td>{i.period}</td><td>{labels[i.state]}</td><td>{i.deadline||'—'}</td>
      <td><button className={btn} disabled={busy} onClick={()=>run(()=>open(i.period,i.employee_id))}>Mở bảng công</button></td></tr>)}</tbody></table>
      {listItems.length===0&&<p className="p-2">Chưa có bảng công trong danh sách.</p>}</div></section>
    {list?.hr&&list.requests.length>0&&<section className={box}><h2>Điều chỉnh chờ duyệt</h2>{list.requests.map(r=><button className={btn} key={r.change_id} onClick={()=>run(()=>open(period,r.employee_id,r.work_date))}>{r.employee_id} · {r.work_date} · {r.reason}</button>)}</section>}
    {list?.hr&&<section className={box}><h2 className="text-lg font-semibold">Cảnh báo theo ngày</h2>
      <div className="max-h-60 overflow-auto">{flags.length===0?'Chưa có cảnh báo.':flags.map(f=><div key={f.employee_id+f.work_date+f.code} className="flex items-center justify-between gap-2 border-b py-2">
      <span>{f.work_date} · {f.full_name} · {f.detail} {f.review_note&&' · '+f.review_note}</span>
      <button className={btn} disabled={busy} onClick={()=>run(()=>open(period,f.employee_id,f.work_date))}>Xem ngày công</button></div>)}</div></section>}
    {detail&&<section className={box}><h2 className="text-xl font-semibold">{detail.full_name} · {detail.period}</h2>
      <p>{labels[detail.state]} · Phiên bản {detail.revision} · Giờ theo lịch {detail.days.reduce((n,d)=>n+d.target,0)} · Giờ làm ghi nhận {total.toFixed(2)}</p>
      <p>Giờ nghỉ đã duyệt {detail.days.reduce((sum,d)=>sum+d.leave.reduce((n,l)=>n+(l.leave_hours??d.target),0),0).toFixed(2)} · Phút ngoài ca {detail.days.reduce((sum,d)=>sum+d.ot_minutes,0)} · Ngày có lượt chấm chưa đủ cặp {detail.days.filter(d=>Boolean(d.check_in)!==Boolean(d.check_out)).length}</p>
      <div className="overflow-x-auto"><table className="w-full whitespace-nowrap text-left text-sm"><thead><tr>
      {['Ngày','Ca / nghỉ trưa','Giờ vào – ra','Giờ công','Muộn / về sớm','Nghỉ phép','OT duyệt / thực tế','Điều chỉnh'].map(h=><th className={td} key={h}>{h}</th>)}</tr></thead>
      <tbody>{detail.days.map(d=><tr key={d.date} className={day===d.date?'bg-blue-50':''}><td className={td}><button onClick={()=>chooseDay(detail,d.date)}>{d.date}</button></td>
      <td>{d.scheduled?d.shift_start+'–'+d.shift_end+' / '+d.lunch+'p':'Ngày nghỉ'}</td><td>{d.check_in||'—'} – {d.check_out||'—'}</td>
      <td>{d.unexcused?'Nghỉ không phép':d.hours??(d.check_in||d.check_out?'Thiếu lượt chấm':'—')}</td><td>{d.late}p / {d.early}p</td>
      <td>{d.leave.map(l=>(labels[l.leave_type]||l.leave_type)+' '+(l.start_time?l.start_time+'–'+l.end_time:'cả ngày')).join(', ')||'—'}</td>
      <td>{d.ot?(d.ot.start_time?d.ot.start_time+'–'+d.ot.end_time:'Đã duyệt theo ngày'):'—'} / {d.ot_minutes}p</td>
      <td>{d.reason&&('Gốc '+(d.raw_in||'—')+'–'+(d.raw_out||'—')+' · '+d.reason)}</td></tr>)}</tbody></table></div>
      <div className="flex flex-wrap gap-3"><label>Ngày đối chiếu <select className={field} value={day} onChange={e=>chooseDay(detail,e.target.value)}>
      <option value="">Cả tháng</option>{detail.days.map(d=><option key={d.date}>{d.date}</option>)}</select></label>
      {list?.hr&&chosen&&<><label>Vào <input type="time" className={field} value={ci} onChange={e=>setCi(e.target.value)}/></label>
      <label>Ra <input type="time" className={field} value={co} onChange={e=>setCo(e.target.value)}/></label></>}</div>
      {(list?.hr||showReport)&&<textarea aria-label="Nội dung" className={field+' w-full'} placeholder="Lý do điều chỉnh, nội dung phản hồi hoặc kết luận" value={note} onChange={e=>setNote(e.target.value)}/>}
      {list?.hr&&<div className="flex flex-wrap gap-2"><button className={btn} disabled={!chosen||!ci||!co||note.trim().length<3||busy}
      onClick={()=>run(()=>post(base+'/adjust',{day,check_in:ci,check_out:co,reason:note,version:chosen?.version}),'Đã ghi nhận yêu cầu điều chỉnh.')}>Điều chỉnh công</button>
      {chosen?.ot&&<button className={btn} disabled={busy||!ci||!co} onClick={()=>window.confirm('Lưu '+ci+'–'+co+' làm khung giờ trong đơn OT đã duyệt?')&&run(()=>post(base+'/ot/'+day,{start:ci,end:co}))}>Ghi khung OT từ đơn</button>}
      {detail.state==='reported'&&<button className={btn} disabled={busy||note.trim().length<3} onClick={()=>run(()=>post(base+'/feedback',{action:'reply',revision:detail.revision,note}))}>Trả lời nhân viên</button>}
      {flags.filter(f=>f.employee_id===detail.employee_id&&f.work_date===day&&!f.reviewed_by).map(f=><button key={f.code} className={btn} disabled={busy||note.trim().length<3} onClick={()=>run(()=>post(detail.period+'/flags/'+detail.employee_id+'/'+day+'/'+f.code,{note}))}>Lưu kết luận · {f.detail}</button>)}</div>}
      {detail.changes.map(c=><div className="border-t py-2" key={c.change_id}>{c.work_date} · {c.original_in?.slice(11,16)||'—'}–{c.original_out?.slice(11,16)||'—'} → {c.new_in.slice(11,16)}–{c.new_out.slice(11,16)} · {c.reason} · {labels[c.state]} · {c.actor}
      {list?.hr&&c.state==='pending'&&c.actor!==user?.user_id&&!own&&['approve','reject'].map(a=><button className={btn} key={a} disabled={busy} onClick={()=>run(()=>post(detail.period+'/changes/'+c.change_id+'/'+a,{}))}>{a==='approve'?'Duyệt':'Từ chối'}</button>)}</div>)}
      {detail.history.length>0&&<details><summary>Lịch sử gửi và phản hồi</summary>{detail.history.map((h,i)=><p key={i}>{new Date(h.created).toLocaleString('vi-VN')} · {labels[h.action]||h.action} · {h.note}</p>)}</details>}
      {own&&['sent','reconfirm'].includes(detail.state)&&<div className="flex gap-3"><button className={btn} disabled={busy||(showReport&&note.trim().length<3)} onClick={()=>showReport?run(()=>post(base+'/feedback',{action:'report',revision:detail.revision,note,day:day||null})):setShowReport(true)}>{showReport?'Gửi báo cáo sai lệch':'Báo cáo sai lệch'}</button>
      <button className={btn} disabled={busy} onClick={()=>run(()=>post(base+'/feedback',{action:'confirm',revision:detail.revision}),'Đã xác nhận bảng công.')}>Xác nhận bảng công</button></div>}
    </section>}
  </main>;
}

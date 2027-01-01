-- Avisos em tempo real das partidas. As regras de acesso valem também aqui: cada jogador só
-- recebe as mudanças das partidas de que participa.
alter publication supabase_realtime add table public.matches, public.match_players, public.match_words;

-- Encerra partidas abandonadas pelos dois lados. Sem o pg_cron o jogo funciona igual, porque cada
-- consulta já aplica as mesmas regras; só ficariam salas velhas no banco.
create extension if not exists pg_cron with schema pg_catalog;
select cron.schedule('word-hunter-partidas', '* * * * *', 'select private.sweep_matches()');

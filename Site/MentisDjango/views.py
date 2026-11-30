from datetime import time
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Avg, BooleanField, Count, Exists, OuterRef, Q, Value
from django.http import HttpResponseForbidden, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from .auth_limits import permitir_tentativa
from .forms import (AvaliacaoSiteForm, CadastroForm, CurriculosProfessorForm, EditarMaterialForm,
                    EditarPerfilForm, LoginForm, RedefinirSenhaForm)
from .models import (Aluno, Assinatura, Aula, Avaliacao, AvaliacaoSite, Curriculo, Disciplina,
                     Favorito, Material, Professor, StatusAula, TipoMaterial, Usuario)
from .painel_resumo import resumo_professor


DIAS = [(0, 'Segunda'), (1, 'Terça'), (2, 'Quarta'), (3, 'Quinta'),
        (4, 'Sexta'), (5, 'Sábado'), (6, 'Domingo')]

DIAS_NOMES = dict(DIAS)

def pk_valido(valor):
    '''Devolve o id como texto se for um inteiro válido; senão, texto vazio.'''
    valor = (valor or '').strip()
    if (valor.isascii() and valor.isdecimal() and len(valor) <= 19
            and 0 < int(valor) <= 9223372036854775807):
        return str(int(valor))
    return ''


def aplicar_filtro_disciplina_curriculo(queryset, disciplina, curriculo):
    if disciplina:
        queryset = queryset.filter(disciplinas__pk=int(disciplina)).distinct()
    if curriculo:
        queryset = queryset.filter(curriculos__pk=int(curriculo)).distinct()
    return queryset

def professores_queryset(usuario=None):
    favorito = (Exists(Favorito.objects.filter(aluno_id=usuario.pk, professor_id=OuterRef('pk')))
                if usuario and usuario.is_authenticated and hasattr(usuario, 'aluno')
                else Value(False, output_field=BooleanField()))
    return Professor.objects.select_related('usuario').prefetch_related('disciplinas').annotate(
        favorito=favorito,
        nota_media=Avg('aulas__avaliacao__nota'),
        total_avaliacoes=Count('aulas__avaliacao', distinct=True),
        aulas_realizadas=Count('aulas', filter=Q(aulas__status=StatusAula.REALIZADA), distinct=True),
        total_materiais=Count('materiais', distinct=True),
    )


def identificar(professor):
    nome = professor.usuario.nome or professor.usuario.get_full_name() or professor.usuario.username
    professor.nome_exibicao = nome
    professor.iniciais = ''.join(parte[0] for parte in nome.split()[:2]).upper()
    return professor


def _professor_logado(request):
    return Professor.objects.filter(usuario=request.user).first()


def pode_ver_materiais(usuario, professor):
    '''
    Diz se o usuário pode abrir os links dos materiais do professor.
    Pode: o próprio professor, o aluno com assinatura ativa e o aluno que já
    marcou aula com ele (aula não cancelada).
    '''
    if not usuario.is_authenticated:
        return False
    if usuario.pk == professor.usuario_id:
        return True
    aluno = Aluno.objects.filter(usuario=usuario).first()
    if aluno is None:
        return False
    if Assinatura.objects.filter(aluno=aluno, professor=professor,
                                 status=Assinatura.Status.ATIVA).exists():
        return True
    return Aula.objects.filter(aluno=aluno, professor=professor).exclude(
        status=StatusAula.CANCELADA).exists()


@never_cache
def principal_view(request, avaliacao_form=None, status=200):
    busca = request.GET.get('q', '').strip()[:200]
    disciplina = request.GET.get('disciplina', '')
    professores = professores_queryset(request.user).order_by('usuario__nome', 'pk')
    if busca:
        professores = professores.filter(Q(usuario__nome__icontains=busca)
            | Q(usuario__username__icontains=busca) | Q(disciplinas__nome__icontains=busca)
            | Q(bio__icontains=busca)).distinct()
    if (disciplina.isascii() and disciplina.isdecimal() and len(disciplina) <= 19
            and 0 < int(disciplina) <= 9223372036854775807):
        disciplina = str(int(disciplina))
        professores = professores.filter(disciplinas__pk=int(disciplina))
    else:
        disciplina = ''
    pagina = Paginator(professores, 15).get_page(request.GET.get('page'))
    for professor in pagina:
        identificar(professor)
    avaliacoes_site = AvaliacaoSite.objects.select_related('usuario')
    resumo = avaliacoes_site.aggregate(media=Avg('nota'), total=Count('pk'))
    reviews = Paginator(avaliacoes_site, 6).get_page(request.GET.get('review_page'))
    propria = avaliacoes_site.filter(usuario=request.user).first() if request.user.is_authenticated else None
    if avaliacao_form is None:
        avaliacao_form = AvaliacaoSiteForm(instance=propria)
    return render(request, 'principal.html', {'professores': pagina, 'busca': busca,
        'avaliacoes_site': reviews, 'resumo_site': resumo, 'avaliacao_site_form': avaliacao_form,
        'propria_avaliacao': propria, 'avaliacao_status': status,
        'avaliacao_login_next': reverse('principal') + '#avaliacoes',
        'disciplina_selecionada': disciplina, 'disciplinas': Disciplina.objects.order_by('nome'),
        'total_professores': Professor.objects.count()}, status=status)


@sensitive_post_parameters('password')
@never_cache
@require_http_methods(['GET', 'POST'])
def login_view(request):
    if request.user.is_authenticated:
        return redirect('principal')
    destino = request.POST.get('next') or request.GET.get('next', '')
    if not url_has_allowed_host_and_scheme(destino, {request.get_host()}, require_https=request.is_secure()):
        destino = reverse('principal')
    form = LoginForm(request, data=request.POST if request.method == 'POST' else None)
    if request.method == 'POST':
        permitido, espera = permitir_tentativa(request, 'login')
        if not permitido:
            form = LoginForm(request, data={})
            form.full_clean()
            form.add_error(None, 'Muitas tentativas. Aguarde 15 minutos antes de tentar novamente.')
            response = render(request, 'login.html', {'form': form, 'next': destino}, status=429)
            response['Retry-After'] = str(espera)
            return response
        if form.is_valid():
            login(request, form.get_user())
            return redirect(destino or reverse('principal'))
    return render(request, 'login.html', {'form': form, 'next': destino})


@require_POST
def logout_view(request):
    logout(request)
    return redirect('principal')


@login_required(login_url='login')
def usuarios_view(request):
    if not request.user.is_staff:
        return HttpResponseForbidden('Acesso restrito à equipe administrativa.')
    busca = request.GET.get('q', '').strip()[:200]
    usuarios = Usuario.objects.select_related('aluno', 'professor').order_by('nome', 'pk')
    if busca:
        usuarios = usuarios.filter(Q(nome__icontains=busca) | Q(email__icontains=busca) | Q(username__icontains=busca))
    pagina = Paginator(usuarios, 10).get_page(request.GET.get('page'))
    for usuario in pagina:
        usuario.nome_exibicao = usuario.nome or usuario.username
        usuario.iniciais = ''.join(p[0] for p in usuario.nome_exibicao.split()[:2]).upper()
        papeis = []
        if hasattr(usuario, 'professor'):
            papeis.append('Professor')
        if hasattr(usuario, 'aluno'):
            papeis.append('Aluno')
        usuario.tipo_exibicao = ' / '.join(papeis) or 'Usuário'
    return render(request, 'usuarios.html', {'usuarios': pagina, 'busca': busca})


@login_required(login_url='login')
def perfil_aluno_view(request):
    aluno = Aluno.objects.select_related('usuario').filter(usuario=request.user).first()
    if aluno is None:
        return render(request, 'perfil_usuario.html', {'aluno': None})
    aulas = Aula.objects.filter(aluno=aluno).select_related('professor__usuario', 'disciplina')
    avaliacoes = Avaliacao.objects.filter(aula__aluno=aluno).select_related(
        'aula__professor__usuario', 'aula__disciplina').order_by('-data', '-pk')
    return render(request, 'perfil_usuario.html', {'aluno': aluno,
        'aulas_realizadas': aulas.filter(status=StatusAula.REALIZADA).count(),
        'avaliacoes': avaliacoes[:10], 'nota_media': avaliacoes.aggregate(media=Avg('nota'))['media'],
        'disciplinas': Disciplina.objects.filter(aulas__aluno=aluno).distinct().order_by('nome'),
        'agenda': aulas.filter(status__in=[StatusAula.AGENDADA, StatusAula.CONFIRMADA],
                               data_hora__gte=timezone.now()).order_by('data_hora', 'pk')[:10]})


@never_cache
def professor_view(request, pk=None):
    if pk is None:
        primeiro = Professor.objects.order_by('pk').first()
        return redirect('professor_detalhe', pk=primeiro.pk) if primeiro else redirect('principal')
    professor = identificar(get_object_or_404(professores_queryset(request.user), pk=pk))
    avaliacoes = Avaliacao.objects.filter(aula__professor=professor).select_related(
        'aula__aluno__usuario', 'aula__disciplina').order_by('-data', '-pk')
    eh_dono = request.user.is_authenticated and request.user.pk == professor.usuario_id
    disponibilidades = [
        {
            'dia': DIAS_NOMES.get(d.dia_semana, str(d.dia_semana)),
            'inicio': d.hora_inicio,
            'fim': d.hora_fim,
        }
        for d in professor.disponibilidades.order_by('dia_semana', 'hora_inicio')
    ]
    return render(request, 'professor.html', {
        'professor': professor,
        'eh_dono': eh_dono,
        'tem_acesso_materiais': pode_ver_materiais(request.user, professor),
        'materiais': professor.materiais.select_related('disciplina').order_by('-data_publicacao')[:12],
        'avaliacoes': avaliacoes[:10],
        'disponibilidades': disponibilidades,
    })


@sensitive_post_parameters('password1', 'password2')
@never_cache
@require_http_methods(['GET', 'POST'])
def cadastro_view(request):
    if request.user.is_authenticated:
        return redirect('principal')
    tipo = 'professor' if request.GET.get('tipo') == 'professor' else 'estudante'
    form = CadastroForm(request.POST if request.method == 'POST' else None,
                        request.FILES if request.method == 'POST' else None,
                        initial={'user_type': tipo})
    if request.method == 'POST':
        permitido, espera = permitir_tentativa(request, 'cadastro')
        if not permitido:
            form.full_clean()
            form.add_error(None, 'Muitas tentativas de cadastro. Aguarde uma hora antes de tentar novamente.')
            response = render(request, 'cadastro.html', {'form': form}, status=429)
            response['Retry-After'] = str(espera)
            return response
        if form.is_valid():
            try:
                usuario = form.save()
            except IntegrityError:
                form.add_error(None, 'Não foi possível criar a conta com estes dados. Confira o usuário e o e-mail.')
            else:
                login(request, usuario)
                if request.POST.get('wizard_mode') == '1':
                    return redirect('cadastro_concluido')
                return redirect('principal')
    return render(request, 'cadastro.html', {'form': form})


@never_cache
@login_required(login_url='login')
@require_GET
def cadastro_concluido_view(request):
    usuario = request.user
    eh_professor = hasattr(usuario, 'professor')

    if eh_professor:
        professor = usuario.professor
        primeira_disc = professor.disciplinas.order_by('nome').first()
        disciplina_nome = primeira_disc.nome if primeira_disc else professor.formacao
        modalidades_map = {
            'ONLINE': 'Online',
            'PRESENCIAL': 'Presencial',
            'HIBRIDA': 'Online e presencial',
        }
        modalidade_exibicao = modalidades_map.get(professor.modalidade, professor.modalidade)
        valor_formatado = f'{professor.valor_hora:.2f}'.replace('.', ',')
        return render(request, 'cadastro_concluido.html', {
            'eh_professor': True,
            'nome': usuario.nome or usuario.username,
            'subtitulo_card': f'Professor(a) · {disciplina_nome}' if disciplina_nome else 'Professor(a)',
            'detalhe_card': f'{modalidade_exibicao} · R$ {valor_formatado} por hora',
            'destino_url': reverse('painel_professor_agenda'),
            'destino_texto': 'Organizar minha agenda',
        })

    aluno = getattr(usuario, 'aluno', None)
    nivel_label = aluno.get_nivel_estudo_display().lower() if (aluno and aluno.nivel_estudo) else ''
    serie_label = aluno.serie if aluno else ''
    if serie_label and nivel_label:
        subtitulo_card = f'Estudante · {serie_label} do {nivel_label}'
    elif serie_label:
        subtitulo_card = f'Estudante · {serie_label}'
    else:
        subtitulo_card = 'Estudante'

    detalhe_card = f'Objetivo: {usuario.bio}' if usuario.bio else (
        f'Instituição: {aluno.escola}' if (aluno and aluno.escola) else 'Conta criada com a tag Novato.'
    )
    return render(request, 'cadastro_concluido.html', {
        'eh_professor': False,
        'nome': usuario.nome or usuario.username,
        'subtitulo_card': subtitulo_card,
        'detalhe_card': detalhe_card,
        'destino_url': reverse('professores'),
        'destino_texto': 'Encontrar professores',
    })


@never_cache
@login_required(login_url='login')
@require_GET
def sessao_perfil_view(request):
    return JsonResponse({'csrfToken': get_token(request), 'userId': request.user.pk})


@never_cache
@login_required(login_url='login')
@require_http_methods(['GET', 'POST'])
def editar_perfil_view(request):
    if hasattr(request.user, 'professor'):
        perfil_url = reverse('professor_detalhe', args=[request.user.professor.pk])
    else:
        perfil_url = reverse('perfil_aluno')
    form = EditarPerfilForm(request.POST if request.method == 'POST' else None,
                            request.FILES if request.method == 'POST' else None, instance=request.user)
    if request.method == 'POST' and form.is_valid():
        try:
            form.save()
        except IntegrityError:
            form.add_error(None, 'Não foi possível salvar. Confira se o usuário e o e-mail já estão em uso.')
        else:
            return redirect(perfil_url)
    return render(request, 'editar_perfil.html', {'form': form, 'perfil_url': perfil_url})


@sensitive_post_parameters('old_password', 'new_password1', 'new_password2')
@never_cache
@login_required(login_url='login')
@require_http_methods(['GET', 'POST'])
def redefinir_senha_view(request):
    perfil_url = (reverse('professor_detalhe', args=[request.user.pk])
                  if hasattr(request.user, 'professor') else reverse('perfil_aluno'))
    form = RedefinirSenhaForm(user=request.user, data=request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        usuario = form.save()
        update_session_auth_hash(request, usuario)
        messages.success(request, 'Sua senha foi redefinida com sucesso.')
        return redirect(perfil_url)
    return render(request, 'redefinir_senha.html', {'form': form, 'perfil_url': perfil_url})


@never_cache
def professores_view(request):
    busca = request.GET.get('q', '').strip()[:200]
    disciplina_id = request.GET.get('disciplina', '')
    tipo_material = request.GET.get('tipo', '')

    professores = professores_queryset(request.user).order_by('usuario__nome', 'pk')

    # 1. Busca geral (nome, username, disciplina, biografia)
    if busca:
        professores = professores.filter(
            Q(usuario__nome__icontains=busca) |
            Q(usuario__username__icontains=busca) |
            Q(disciplinas__nome__icontains=busca) |
            Q(bio__icontains=busca)
        ).distinct()

    # 2. Filtro por disciplina
    if (disciplina_id.isascii() and disciplina_id.isdecimal() and len(disciplina_id) <= 19
            and 0 < int(disciplina_id) <= 9223372036854775807):
        disciplina_id = str(int(disciplina_id))
        professores = professores.filter(disciplinas__pk=int(disciplina_id))
    else:
        disciplina_id = ''

    # 3. Filtro por tipo de material oferecido pelo professor
    if tipo_material:
        professores = professores.filter(materiais__tipo__icontains=tipo_material).distinct()

    pagina = Paginator(professores, 8).get_page(request.GET.get('page'))
    for professor in pagina:
        identificar(professor)

    return render(request, 'professores.html', {
        'professores': pagina,
        'busca': busca,
        'disciplina_selecionada': disciplina_id,
        'tipo_selecionado': tipo_material,
        'disciplinas': Disciplina.objects.order_by('nome'),
    })


@never_cache
@login_required(login_url='login')
@require_POST
def avaliar_site_view(request):
    propria = AvaliacaoSite.objects.filter(usuario=request.user).first()
    form = AvaliacaoSiteForm(request.POST, instance=propria)
    if not form.is_valid():
        return principal_view(request, avaliacao_form=form, status=400)
    AvaliacaoSite.objects.update_or_create(usuario=request.user, defaults={
        'nota': form.cleaned_data['nota'], 'comentario': form.cleaned_data['comentario']})
    return redirect(reverse('principal') + '?avaliacao=salva#avaliacoes')


def sobre_view(request):
    return render(request, 'sobre.html')


@login_required(login_url='login')
def materiais_view(request):
    # Professor tem a própria área de materiais no painel.
    if _professor_logado(request) is not None:
        return redirect(reverse('painel_professor') + '#materiais')
    materiais = []
    aluno = Aluno.objects.filter(usuario=request.user).first()
    if aluno:
        com_aula = Aula.objects.filter(aluno=aluno).exclude(
            status=StatusAula.CANCELADA).values('professor')
        assinados = Assinatura.objects.filter(aluno=aluno, status=Assinatura.Status.ATIVA).values('professor')
        materiais = (Material.objects.filter(Q(professor__in=com_aula) | Q(professor__in=assinados))
                     .select_related('professor__usuario', 'disciplina')
                     .order_by('professor__usuario__nome', '-data_publicacao'))
    return render(request, 'materiais.html', {'materiais': materiais, 'aluno': aluno})


# ===== PAINEL DO PROFESSOR =====

@login_required(login_url='login')
def painel_professor_view(request):
    professor = _professor_logado(request)
    if professor is None:
        messages.error(request, 'Esta área é só para professores.')
        return redirect('principal')

    disponibilidades = {d.dia_semana: d for d in professor.disponibilidades.all()}
    dias = []
    for codigo, nome in DIAS:
        d = disponibilidades.get(codigo)
        dias.append({
            'codigo': codigo,
            'nome': nome,
            'ativo': d is not None,
            'inicio': d.hora_inicio if d else time(8, 0),
            'fim': d.hora_fim if d else time(18, 0),
        })

    return render(request, 'painel_professor.html', {
        'professor': professor,
        'dias': dias,
        'disciplinas': professor.disciplinas.all(),
        'materiais': professor.materiais.select_related('disciplina').order_by('-data_publicacao'),
        'resumo': resumo_professor(professor),
    })


@login_required(login_url='login')
@require_POST
def painel_professor_agenda(request):
    professor = _professor_logado(request)
    if professor is None:
        messages.error(request, 'Esta área é só para professores.')
        return redirect('principal')

    horarios = []
    for codigo, nome in DIAS:
        if not request.POST.get(f'ativo_{codigo}'):
            continue
        try:
            inicio = time.fromisoformat(request.POST.get(f'inicio_{codigo}', ''))
            fim = time.fromisoformat(request.POST.get(f'fim_{codigo}', ''))
        except ValueError:
            messages.error(request, f'Horário inválido em {nome}.')
            return redirect(reverse('painel_professor') + '#agenda')
        if inicio >= fim:
            messages.error(request, f'Em {nome}, o término deve ser depois do início.')
            return redirect(reverse('painel_professor') + '#agenda')
        horarios.append((codigo, inicio, fim))

    professor.disponibilidades.all().delete()
    for codigo, inicio, fim in horarios:
        professor.disponibilidades.create(dia_semana=codigo, hora_inicio=inicio, hora_fim=fim)

    messages.success(request, 'Agenda atualizada.')
    return redirect(reverse('painel_professor') + '#agenda')


@login_required(login_url='login')
@require_POST
def painel_professor_assinatura(request):
    '''Salva o preço mensal da assinatura e a chave PIX do professor.'''
    professor = _professor_logado(request)
    if professor is None:
        messages.error(request, 'Esta área é só para professores.')
        return redirect('principal')

    valor_texto = request.POST.get('valor_assinatura', '').strip().replace(',', '.')
    chave_pix = request.POST.get('chave_pix', '').strip()
    destino = reverse('painel_professor') + '#assinatura'

    valor = None
    if valor_texto:
        try:
            valor = Decimal(valor_texto)
        except InvalidOperation:
            messages.error(request, 'Informe o valor da assinatura como número, por exemplo 49,90.')
            return redirect(destino)
        if valor <= 0 or valor >= Decimal('1000000'):
            messages.error(request, 'O valor da assinatura deve ser maior que zero.')
            return redirect(destino)
        valor = valor.quantize(Decimal('0.01'))
    if len(chave_pix) > 120:
        messages.error(request, 'A chave PIX pode ter no máximo 120 caracteres.')
        return redirect(destino)

    professor.valor_assinatura = valor
    professor.chave_pix = chave_pix
    professor.save(update_fields=['valor_assinatura', 'chave_pix'])
    messages.success(request, 'Plano de assinatura atualizado.')
    return redirect(destino)


@login_required(login_url='login')
@require_POST
def painel_professor_material_criar(request):
    professor = _professor_logado(request)
    if professor is None:
        messages.error(request, 'Esta área é só para professores.')
        return redirect('principal')

    titulo = request.POST.get('titulo', '').strip()
    url = request.POST.get('link', '').strip()
    disciplina = Disciplina.objects.filter(pk=request.POST.get('disciplina') or None).first()

    if disciplina is None:
        messages.error(request, 'Selecione uma disciplina.')
        return redirect(reverse('painel_professor') + '#materiais')
    if not titulo:
        messages.error(request, 'Informe um título para o material.')
        return redirect(reverse('painel_professor') + '#materiais')
    if not url:
        messages.error(request, 'Informe o link do material.')
        return redirect(reverse('painel_professor') + '#materiais')
    tipo = request.POST.get('tipo', '')
    if tipo not in TipoMaterial.values:
        messages.error(request, 'Escolha um tipo de material válido.')
        return redirect(reverse('painel_professor') + '#materiais')

    Material.objects.create(
        professor=professor,
        disciplina=disciplina,
        titulo=titulo,
        tipo=tipo,
        descricao=request.POST.get('descricao', '').strip(),
        url=url,
        data_publicacao=timezone.now(),
    )
    messages.success(request, 'Material publicado.')
    return redirect(reverse('painel_professor') + '#materiais')


@login_required(login_url='login')
@require_POST
def painel_professor_material_excluir(request, pk):
    professor = _professor_logado(request)
    if professor is None:
        messages.error(request, 'Esta área é só para professores.')
        return redirect('principal')
    get_object_or_404(Material, pk=pk, professor=professor).delete()
    messages.success(request, 'Material excluído.')
    return redirect(reverse('painel_professor') + '#materiais')


@never_cache
@login_required(login_url='login')
@require_http_methods(['GET', 'POST'])
def painel_professor_material_editar(request, pk):
    professor = _professor_logado(request)
    if professor is None:
        return HttpResponseForbidden('Esta área é só para professores.')
    # A propriedade é conferida tanto ao abrir quanto ao enviar o formulário.
    material = get_object_or_404(Material, pk=pk, professor=professor)
    form = EditarMaterialForm(
        request.POST if request.method == 'POST' else None, instance=material,
    )
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Material atualizado.')
        return redirect(reverse('painel_professor') + '#materiais')
    return render(request, 'editar_material.html', {'form': form, 'material': material})

from .models import (Aluno, Aula, Assinatura, Avaliacao, AvaliacaoSite, Disciplina,
                     Material, Professor, StatusAula, Usuario)

@login_required(login_url='login')
@require_http_methods(['GET', 'POST'])
def assinatura_professor_view(request, pk):
    professor = identificar(get_object_or_404(professores_queryset(), pk=pk))
    eh_dono = request.user.pk == professor.usuario_id
    aluno = Aluno.objects.filter(usuario=request.user).first()

    assinatura = None
    if aluno is not None:
        assinatura = Assinatura.objects.filter(aluno=aluno, professor=professor).first()
        if assinatura and assinatura.status == Assinatura.Status.CANCELADA:
            assinatura = None

    if request.method == 'POST':
        if aluno is None:
            messages.error(request, 'Somente estudantes podem assinar materiais.')
        elif assinatura is None:
            Assinatura.objects.update_or_create(
                aluno=aluno, professor=professor,
                defaults={'status': Assinatura.Status.AGUARDANDO},
            )
            messages.success(request, 'Pedido registrado. Faça o PIX para liberar os materiais.')
        return redirect('assinatura_professor', pk=professor.pk)

    tem_acesso = pode_ver_materiais(request.user, professor)
    materiais = professor.materiais.select_related('disciplina').order_by('-data_publicacao')

    return render(request, 'assinatura_professor.html', {
        'professor': professor,
        'eh_dono': eh_dono,
        'aluno': aluno,
        'assinatura': assinatura,
        'tem_acesso': tem_acesso,
        'materiais': materiais,
    })

@never_cache
@login_required(login_url='login')
@require_http_methods(['GET', 'POST'])
def editar_curriculos_view(request):
    professor = _professor_logado(request)
    if professor is None:
        return HttpResponseForbidden('Esta área é só para professores.')
    form = CurriculosProfessorForm(
        request.POST if request.method == 'POST' else None, instance=professor)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Currículos atualizados.')
        return redirect('professor_detalhe', pk=professor.pk)
    return render(request, 'editar_curriculos.html', {'form': form, 'professor': professor})


@require_GET
def politica_privacidade_view(request):
    return render(request, 'politica_privacidade.html')
